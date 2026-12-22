from __future__ import annotations

import io
import math
import os
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import cv2
import numpy as np
from PIL import Image, ImageDraw

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None

try:
    from faster_whisper import WhisperModel
except ImportError:
    WhisperModel = None


DEFAULT_STORYBOARD_DIR = (
    Path(__file__).resolve().parent.parent / ".web_state" / "storyboards"
)
_WHISPER_MODEL: Any = None


def _get_ffmpeg_exe() -> str | None:
    if imageio_ffmpeg is not None:
        try:
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass
    return None


def _get_whisper_model() -> Any:
    global _WHISPER_MODEL
    if WhisperModel is None:
        return None
    if _WHISPER_MODEL is None:
        try:
            _WHISPER_MODEL = WhisperModel("tiny", device="cpu", compute_type="int8")
        except Exception:
            _WHISPER_MODEL = False
    return _WHISPER_MODEL if _WHISPER_MODEL is not False else None


def transcribe_video_speech(video_path: Path) -> list[dict[str, Any]]:
    """Extract 16kHz mono audio via ffmpeg and transcribe Vietnamese speech via Faster-Whisper."""
    ffmpeg_exe = _get_ffmpeg_exe()
    model = _get_whisper_model()
    if not ffmpeg_exe or not model or not video_path.exists():
        return []
    tmp_wav = None
    try:
        fd, tmp_wav_str = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        tmp_wav = Path(tmp_wav_str)
        cmd = [ffmpeg_exe, "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(tmp_wav)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if res.returncode != 0 or not tmp_wav.exists() or tmp_wav.stat().st_size < 1000:
            return []
        with wave.open(str(tmp_wav), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
            audio_np = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if len(audio_np) < 8000:
            return []
        segments, _ = model.transcribe(
            audio_np,
            beam_size=1,
            language="vi",
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400},
        )
        dialogue = []
        for s in segments:
            txt = str(s.text or "").strip()
            if txt:
                dialogue.append(
                    {
                        "start": round(float(s.start), 1),
                        "end": round(float(s.end), 1),
                        "text": txt,
                    }
                )
        return dialogue[:25]
    except Exception:
        return []
    finally:
        if tmp_wav and tmp_wav.exists():
            try:
                tmp_wav.unlink()
            except Exception:
                pass


def build_storyboard_from_thumbnails(
    thumbnail_urls: list[str],
    *,
    video_id: str = "",
    output_dir: Path = DEFAULT_STORYBOARD_DIR,
) -> dict[str, Any]:
    """Fallback storyboard builder using Meta Graph API timeline thumbnails when .mp4 download is 403-restricted."""
    urls = [str(u or "").strip() for u in (thumbnail_urls or []) if str(u or "").strip().startswith(("http://", "https://"))][:12]
    if not urls:
        return {"ok": False, "error": "Không có thumbnail timeline để dựng storyboard."}

    images: list[Image.Image] = []
    for u in urls:
        try:
            req = Request(u, headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(req, timeout=6) as resp:
                raw = resp.read(2_000_000)
            if raw:
                images.append(Image.open(io.BytesIO(raw)).convert("RGB"))
        except Exception:
            continue
    if not images:
        return {"ok": False, "error": "Không tải được thumbnail nào từ Meta."}

    cols = 4 if len(images) > 6 else 3
    rows_n = math.ceil(len(images) / cols)
    tile_w, tile_h = 280, 280
    canvas = Image.new("RGB", (cols * tile_w, rows_n * tile_h), (14, 18, 28))
    draw = ImageDraw.Draw(canvas)
    labels: list[str] = []
    for idx, pil_im in enumerate(images):
        r_i, c_i = divmod(idx, cols)
        x0, y0 = c_i * tile_w, r_i * tile_h
        im_copy = pil_im.copy()
        im_copy.thumbnail((tile_w - 6, tile_h - 6))
        px = x0 + (tile_w - im_copy.width) // 2
        py = y0 + (tile_h - im_copy.height) // 2
        canvas.paste(im_copy, (px, py))
        lbl = f"Mốc {idx + 1}/{len(images)}"
        labels.append(lbl)
        draw.rectangle([x0 + 8, y0 + 8, x0 + 110, y0 + 30], fill=(0, 0, 0))
        draw.text((x0 + 14, y0 + 13), lbl, fill=(255, 255, 255))

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=85)
    jpeg_bytes = buf.getvalue()
    safe_id = "".join(ch for ch in str(video_id or "clip") if ch.isalnum() or ch in ("_", "-"))[:64] or "clip"
    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / f"{safe_id}.jpg"
    out_file.write_bytes(jpeg_bytes)

    return {
        "ok": True,
        "storyboard_path": str(out_file),
        "storyboard_filename": out_file.name,
        "storyboard_url": f"/api/storyboards/{out_file.name}",
        "storyboard_bytes": jpeg_bytes,
        "duration_seconds": 0.0,
        "interval_seconds": 0,
        "frames_extracted": len(images),
        "timestamps": labels,
        "dialogue": [],
        "transcript": "",
    }


def build_video_storyboard(
    video_source: str,
    *,
    video_id: str = "",
    interval_seconds: int = 5,
    max_frames: int = 16,
    transcribe: bool = True,
    output_dir: Path = DEFAULT_STORYBOARD_DIR,
    thumbnail_urls: list[str] | None = None,
) -> dict[str, Any]:
    """Sample Hook (1s, 3s) + regular 5s/10s jumps + end frame into one timestamped JPEG storyboard."""
    source = str(video_source or "").strip()
    if not source:
        return {"ok": False, "error": "Thiếu video_source."}

    interval = max(2, min(int(interval_seconds or 5), 30))
    capped_frames = max(4, min(int(max_frames or 16), 24))
    tmp_video: Path | None = None
    video_path: Path | None = None

    try:
        if source.startswith(("http://", "https://")):
            req = Request(source, headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(req, timeout=25) as resp:
                raw = resp.read(40_000_000)
            if not raw:
                return {"ok": False, "error": "Không tải được dữ liệu video."}
            fd, tmp_str = tempfile.mkstemp(suffix=".mp4")
            os.close(fd)
            tmp_video = Path(tmp_str)
            tmp_video.write_bytes(raw)
            video_path = tmp_video
        else:
            p = Path(source)
            if not p.exists():
                return {"ok": False, "error": f"Không tìm thấy file video: {source}"}
            video_path = p

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return {"ok": False, "error": "OpenCV không mở được file video."}

        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = total_frames / fps if fps > 0 else 0.0

        # Adaptive step: 5s for reels/short videos <= 90s, 10s for longer clips (or user override)
        step = float(interval if duration <= 90.0 else max(interval, 10))
        sample_secs: list[float] = []
        if duration <= 0.5:
            sample_secs = [0.0]
        else:
            if duration > 1.0:
                sample_secs.append(1.0)
            if duration > 3.2:
                sample_secs.append(3.0)
            t = step
            while t < duration - 0.5:
                if not sample_secs or (t - sample_secs[-1]) >= 1.5:
                    sample_secs.append(round(t, 1))
                t += step
            end_sec = round(max(0.0, duration - 0.5), 1)
            if not sample_secs or (end_sec - sample_secs[-1]) >= 1.5:
                sample_secs.append(end_sec)
            if len(sample_secs) < 4 and duration >= 2.0:
                sample_secs = [round((i + 0.5) * duration / 4.0, 1) for i in range(4)]

        page_secs = sample_secs[:capped_frames]
        cols = 4 if len(page_secs) > 6 else 3
        rows_n = math.ceil(len(page_secs) / cols)
        tile_w, tile_h = 280, 280
        canvas = Image.new("RGB", (cols * tile_w, rows_n * tile_h), (14, 18, 28))
        draw = ImageDraw.Draw(canvas)
        timestamps: list[str] = []

        for idx, ts_sec in enumerate(page_secs):
            frame_no = min(max(0, total_frames - 1), int(ts_sec * fps))
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ok, bgr = cap.read()
            ts_str = f"{int(ts_sec // 60):02d}:{int(ts_sec % 60):02d}"
            timestamps.append(ts_str)
            r_i, c_i = divmod(idx, cols)
            x0, y0 = c_i * tile_w, r_i * tile_h
            if ok and bgr is not None:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                pil_im = Image.fromarray(rgb)
                pil_im.thumbnail((tile_w - 6, tile_h - 6))
                px = x0 + (tile_w - pil_im.width) // 2
                py = y0 + (tile_h - pil_im.height) // 2
                canvas.paste(pil_im, (px, py))
            draw.rectangle([x0 + 8, y0 + 8, x0 + 96, y0 + 30], fill=(0, 0, 0))
            draw.text((x0 + 14, y0 + 13), f"#{idx + 1} {ts_str}", fill=(255, 255, 255))
        cap.release()

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=85)
        jpeg_bytes = buf.getvalue()

        safe_id = "".join(ch for ch in str(video_id or "clip") if ch.isalnum() or ch in ("_", "-"))[:64] or "clip"
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file = output_dir / f"{safe_id}.jpg"
        out_file.write_bytes(jpeg_bytes)

        dialogue = transcribe_video_speech(video_path) if transcribe else []
        transcript_text = " ".join(seg["text"] for seg in dialogue).strip()

        return {
            "ok": True,
            "storyboard_path": str(out_file),
            "storyboard_filename": out_file.name,
            "storyboard_url": f"/api/storyboards/{out_file.name}",
            "storyboard_bytes": jpeg_bytes,
            "duration_seconds": round(duration, 1),
            "interval_seconds": int(step),
            "frames_extracted": len(page_secs),
            "timestamps": timestamps,
            "dialogue": dialogue,
            "transcript": transcript_text[:1500],
        }
    except Exception as exc:
        if thumbnail_urls:
            fb = build_storyboard_from_thumbnails(thumbnail_urls, video_id=video_id, output_dir=output_dir)
            if fb.get("ok"):
                return fb
        return {"ok": False, "error": str(exc)[:220]}
    finally:
        if tmp_video and tmp_video.exists():
            try:
                tmp_video.unlink()
            except Exception:
                pass
