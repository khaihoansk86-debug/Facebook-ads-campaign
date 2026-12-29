"""Modular N-Project Registry, 4-File Project Isolation & Industry Blueprints.

Each Project lives as an isolated module under `projects/<project_id>/`:
  1. `manifest.json`       - Infrastructure & Routing (pages, ad_account_ids, pixel_ids, dataset_id, geo_mode, CAPI/reply flags)
  2. `knowledge_manual.md` - Human-locked Ground Truth (prices, SKUs, branch addresses, policies, forbidden claims)
  3. `voice_learned.md`    - AI-learned customer pronouns, tone & winning sample conversations
  4. `ads_playbook.md`     - Project-specific ad strategy, benchmarks & 72h rules

Shared engines read from the active Project Module instead of hardcoding any single brand.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PROJECTS_DIR = ROOT_DIR / "projects"
DEFAULT_PROJECT_KNOWLEDGE_DIR = ROOT_DIR / "project_knowledge"
DEFAULT_META_PROJECTS_PATH = ROOT_DIR / ".web_state" / "meta_projects.json"

_MODULE_LOCK = threading.RLock()

MODEL_BLUEPRINTS: dict[str, dict[str, Any]] = {
    "SPA_MESSAGING": {
        "label": "Spa / Clinic · Tin nhắn & Đặt lịch",
        "geo_mode": "locked_radius",
        "kpi_focus": "CPL_MESSAGES_AND_BOOKING",
        "capi_event_name": "LeadSubmitted",
        "default_objective": "OUTCOME_ENGAGEMENT -> CONVERSATIONS",
        "default_target_age": [18, 34],
        "default_gender": [2],
        "sales_profile": {
            "discovery_focus": "tình trạng thực tế và nhu cầu của khách",
            "closing_cta": "ghé kiểm tra & tư vấn trực tiếp tại cơ sở",
            "trust_anchor": "quy trình chuẩn, tư vấn đúng nhu cầu và bảo hành rõ ràng",
            "booking_noun": "giữ lịch hẹn",
            "address": "",
        },
        "default_quick_replies": [
            {"title": "Tư vấn dịch vụ phù hợp", "payload": "FLOW_ASK_PACKAGE"},
            {"title": "Xem bảng giá ưu đãi", "payload": "FLOW_ASK_PRICE"},
            {"title": "Đặt lịch hẹn hôm nay", "payload": "FLOW_BOOK_TODAY"},
        ],
        "default_canned_replies": [
            {
                "id": "tpl_spa_price",
                "title": "Báo khoảng giá dịch vụ & Mời kiểm tra trực tiếp",
                "category": "Báo giá",
                "text": "Dạ bên em đang có các gói dịch vụ từ cơ bản đến chuyên sâu ạ. Mình nhắn giúp em tình trạng hiện tại hoặc khung giờ rảnh để bên em tư vấn đúng gói nhẹ chi phí nhất và giữ lịch cho mình nha!",
            },
            {
                "id": "tpl_spa_book",
                "title": "Xin SĐT & Chốt khung giờ hẹn",
                "category": "Chốt lịch",
                "text": "Dạ em giữ suất ưu đãi hôm nay cho mình nhé. Mình cho em xin SĐT + khung giờ ghé tiện nhất để kỹ thuật viên chuẩn bị chu đáo đón mình ạ!",
            },
        ],
        "knowledge_template": """# Kiến thức Cứng Dự án — {name}

> File này do **con người quản trị** — AI chỉ ĐỌC để trả lời khách, **không tự ghi đè**.

## 1. Dịch vụ & Bảng giá chuẩn
- (Điền tên dịch vụ + giá niêm yết + ưu đãi thật, ví dụ: Dịch vụ A: XXX.000đ)

## 2. Địa chỉ & Giờ mở cửa
- Địa chỉ: (Điền địa chỉ cơ sở)
- Giờ làm việc: 08:00 – 20:30 hằng ngày

## 3. Chính sách bảo hành & Quy tắc tư vấn
- Chưa có trong danh sách thì không tự bịa giá.
- Ca phức tạp / cần chỉ định chuyên môn -> đẩy nhân viên xử lý.
""",
    },
    "LOCAL_SERVICE": {
        "label": "Dịch vụ Địa phương (Nha khoa / Gym / Salon)",
        "geo_mode": "locked_radius",
        "kpi_focus": "CPL_MESSAGES_AND_BOOKING",
        "capi_event_name": "LeadSubmitted",
        "default_objective": "OUTCOME_ENGAGEMENT -> CONVERSATIONS",
        "default_target_age": [20, 45],
        "default_gender": [],
        "sales_profile": {
            "discovery_focus": "nhu cầu dịch vụ và khung giờ khách tiện ghé",
            "closing_cta": "ghé trực tiếp kiểm tra & nhận tư vấn chi tiết",
            "trust_anchor": "đội ngũ chuyên môn rõ ràng, báo giá minh bạch trước khi làm",
            "booking_noun": "đặt lịch hẹn",
            "address": "",
        },
        "default_quick_replies": [
            {"title": "Tư vấn nhu cầu", "payload": "FLOW_ASK_PACKAGE"},
            {"title": "Hỏi chi phí dự kiến", "payload": "FLOW_ASK_PRICE"},
            {"title": "Đặt lịch hẹn", "payload": "FLOW_BOOK_TODAY"},
        ],
        "default_canned_replies": [
            {
                "id": "tpl_local_intro",
                "title": "Hỏi nhu cầu & Báo hướng tư vấn",
                "category": "Mở đầu",
                "text": "Dạ chào anh/chị, mình đang quan tâm dịch vụ nào để bên em kiểm tra và báo khoảng chi phí dự kiến sát nhất cho mình ạ?",
            },
            {
                "id": "tpl_local_book",
                "title": "Chốt SĐT & Lịch hẹn tại cơ sở",
                "category": "Chốt lịch",
                "text": "Dạ mình cho bên em xin SĐT + khung giờ tiện ghé để em đặt lịch trước, tới nơi không cần chờ lâu ạ!",
            },
        ],
        "knowledge_template": """# Kiến thức Cứng Dự án — {name}

## 1. Danh mục Dịch vụ & Bảng giá
- (Điền bảng giá & gói dịch vụ chính)

## 2. Cơ sở & Lịch hẹn
- Địa chỉ: (Điền địa chỉ)
- Hotline: (Điền SĐT)

## 3. Lưu ý & Cam kết
- (Điền chính sách bảo hành / cam kết)
""",
    },
    "HYBRID": {
        "label": "Bán lẻ + Tư vấn chuyên môn (Nhà thuốc / Derma / COD + Quầy)",
        "geo_mode": "locked_radius",
        "kpi_focus": "CPL_AND_ORDER_COD",
        "capi_event_name": "LeadSubmitted",
        "default_objective": "OUTCOME_ENGAGEMENT / OUTCOME_SALES",
        "default_target_age": [20, 45],
        "default_gender": [],
        "sales_profile": {
            "discovery_focus": "sản phẩm/tình trạng và khách muốn giao tận nơi hay ghé quầy",
            "closing_cta": "tư vấn đúng loại phù hợp rồi giao tận nơi hoặc giữ sẵn tại quầy",
            "trust_anchor": "hàng chính hãng rõ nguồn gốc, chuyên viên hướng dẫn dùng chi tiết",
            "booking_noun": "lên đơn / giữ hàng",
            "address": "",
        },
        "default_quick_replies": [
            {"title": "Kiểm tra tồn kho & giá", "payload": "FLOW_ASK_PRICE"},
            {"title": "Tư vấn chọn sản phẩm", "payload": "FLOW_ASK_PACKAGE"},
            {"title": "Đặt giao hàng COD", "payload": "FLOW_BOOK_TODAY"},
        ],
        "default_canned_replies": [
            {
                "id": "tpl_hybrid_check",
                "title": "Hỏi sản phẩm & Nhu cầu giao COD / ghé quầy",
                "category": "Tư vấn sản phẩm",
                "text": "Dạ mình đang tìm dòng sản phẩm nào để bên em kiểm tra giá & tình trạng kho báo mình ngay nha? Mình muốn giao COD tận nơi hay ghé quầy lấy ạ?",
            },
            {
                "id": "tpl_hybrid_cod",
                "title": "Xin thông tin lên đơn ship COD",
                "category": "Chốt đơn",
                "text": "Dạ để bên em lên đơn giữ hàng cho mình nha, mình nhắn giúp em Tên + SĐT + Địa chỉ nhận hàng nhé ạ!",
            },
        ],
        "knowledge_template": """# Kiến thức Cứng Dự án — {name}

## 1. Sản phẩm chủ lực & Giá bán
- (Điền SKU / tên sản phẩm + quy cách + giá)

## 2. Giao hàng, Freeship & Đổi trả
- Phí ship & ngưỡng freeship: (VD: Freeship đơn từ XXXk)
- Hình thức thanh toán: COD / Chuyển khoản

## 3. Quy tắc chuyển chuyên viên (Escalation)
- Ca hỏi liều dùng đặc trị, hạn sử dụng cụ thể hoặc khiếu nại đơn vận chuyển -> chuyển chuyên viên kiểm tra kho/dược sĩ.
""",
    },
    "PIXEL_ECOM": {
        "label": "Thương mại điện tử / Thời trang (Pixel Purchase + Inbox chốt đơn)",
        "geo_mode": "nationwide",
        "kpi_focus": "PIXEL_CPA_AND_ROAS",
        "capi_event_name": "Purchase",
        "default_objective": "OUTCOME_SALES -> PURCHASE",
        "default_target_age": [18, 40],
        "default_gender": [2],
        "sales_profile": {
            "discovery_focus": "mẫu, màu sắc, size hoặc chiều cao/cân nặng",
            "closing_cta": "chọn đúng mẫu/size và giữ hàng trước khi hết",
            "trust_anchor": "chuẩn form chất liệu, kiểm tra hàng & hỗ trợ đổi size linh hoạt",
            "booking_noun": "lên đơn giữ mẫu",
            "address": "",
        },
        "default_quick_replies": [
            {"title": "Tư vấn chọn size & màu", "payload": "FLOW_ASK_PACKAGE"},
            {"title": "Xem giá & phí ship", "payload": "FLOW_ASK_PRICE"},
            {"title": "Đặt hàng ngay", "payload": "FLOW_BOOK_TODAY"},
        ],
        "default_canned_replies": [
            {
                "id": "tpl_ecom_size",
                "title": "Hỏi mẫu/màu + Chiều cao cân nặng chọn size",
                "category": "Tư vấn Size",
                "text": "Dạ mẫu này bên shop có đủ size chuẩn form ạ. Bạn cho shop xin chiều cao + cân nặng và màu mình thích để shop tư vấn size vừa đẹp nhất nhé!",
            },
            {
                "id": "tpl_ecom_order",
                "title": "Xin Tên + SĐT + Địa chỉ chốt đơn ship",
                "category": "Chốt đơn",
                "text": "Dạ ok bạn nhé, bạn cho shop xin Tên người nhận + SĐT + Địa chỉ để shop kiểm tra tồn kho và lên đơn gửi sớm cho mình nha!",
            },
        ],
        "knowledge_template": """# Kiến thức Cứng Dự án — {name}

## 1. Bảng size & Sản phẩm chủ lực
- (Điền bảng quy đổi size theo chiều cao/cân nặng + giá bán các mẫu chủ lực)

## 2. Ship & Chính sách đổi trả
- Phí ship: (VD: Đồng giá XXk / Freeship từ đơn XXXk)
- Chính sách đổi size: (VD: Hỗ trợ đổi size trong 7 ngày)
""",
    },
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slugify_project_id(raw: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", str(raw or "").strip().lower()).strip("-")
    return s or f"proj-{int(datetime.now(timezone.utc).timestamp())}"


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_model_blueprint(model_kind: str) -> dict[str, Any]:
    mk = str(model_kind or "HYBRID").strip().upper()
    return dict(MODEL_BLUEPRINTS.get(mk) or MODEL_BLUEPRINTS["HYBRID"])


def resolve_project_geo_mode(project_obj: dict[str, Any] | None = None, *, model_kind: str = "") -> str:
    p = project_obj or {}
    explicit = str(p.get("geo_mode") or "").strip().lower()
    if explicit in {"locked_radius", "nationwide"}:
        return explicit
    mk = str(model_kind or p.get("model") or "SPA_MESSAGING").strip().upper()
    return str(get_model_blueprint(mk).get("geo_mode") or "locked_radius")


def get_project_manual_knowledge(
    project_id: str,
    *,
    projects_dir: Path | None = None,
) -> str:
    pid = str(project_id or "").strip().lower()
    if not pid:
        return ""
    p_root = Path(projects_dir) if projects_dir is not None else DEFAULT_PROJECTS_DIR
    f = p_root / pid / "knowledge_manual.md"
    if not f.is_file():
        return ""
    try:
        return f.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _snapshot_project_module(
    pdir: Path,
    *,
    actor: str = "Staff / Operator",
    reason: str = "update",
    max_snapshots: int = 15,
) -> str:
    """Capture a lightweight rollback snapshot before updating operational Project Module files."""
    targets = ("manifest.json", "knowledge_manual.md", "voice_learned.md", "ads_playbook.md")
    files_blob: dict[str, str] = {}
    for fname in targets:
        fp = pdir / fname
        if fp.is_file():
            try:
                files_blob[fname] = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
    if not files_blob:
        return ""
    hdir = pdir / ".history"
    hdir.mkdir(parents=True, exist_ok=True)
    snap_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    cand = snap_id
    suffix = 1
    while (hdir / f"{cand}.json").exists():
        suffix += 1
        cand = f"{snap_id}_{suffix}"
    payload = {
        "snapshot_id": cand,
        "saved_at": _utc_now_iso(),
        "actor": str(actor or "Staff / Operator")[:80],
        "reason": str(reason or "update")[:80],
        "files": files_blob,
    }
    _write_json_atomic(hdir / f"{cand}.json", payload)
    snaps = sorted(hdir.glob("*.json"), key=lambda x: x.name, reverse=True)
    for stale in snaps[max(1, int(max_snapshots)) :]:
        try:
            stale.unlink()
        except OSError:
            pass
    return cand


def list_project_module_history(
    project_id: str,
    *,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    limit: int = 12,
) -> list[dict[str, Any]]:
    pid = _slugify_project_id(project_id)
    hdir = Path(projects_dir) / pid / ".history"
    if not hdir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for fp in sorted(hdir.glob("*.json"), key=lambda x: x.name, reverse=True)[: max(1, int(limit))]:
        doc = _read_json_safe(fp)
        if not doc:
            continue
        files_map = doc.get("files") if isinstance(doc.get("files"), dict) else {}
        out.append({
            "snapshot_id": str(doc.get("snapshot_id") or fp.stem),
            "saved_at": str(doc.get("saved_at") or ""),
            "actor": str(doc.get("actor") or "Staff"),
            "reason": str(doc.get("reason") or "update"),
            "files": sorted(files_map.keys()),
        })
    return out


def rollback_project_module(
    project_id: str,
    snapshot_id: str,
    *,
    actor: str = "Staff / Operator",
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    knowledge_dir: Path = DEFAULT_PROJECT_KNOWLEDGE_DIR,
    meta_projects_path: Path = DEFAULT_META_PROJECTS_PATH,
    activity_store: Path | None = None,
) -> dict[str, Any]:
    """Restore a Project Module (`manifest.json`, `knowledge_manual.md`, `voice_learned.md`, `ads_playbook.md`) from snapshot."""
    from ads_core.cockpit_service import DEFAULT_AI_ACTIVITY_PATH, record_ai_activity, save_meta_project

    pid = _slugify_project_id(project_id)
    safe_sid = re.sub(r"[^A-Za-z0-9_T-]", "", str(snapshot_id or "").strip())
    if not pid or not safe_sid:
        raise ValueError("Thiếu mã Dự án hoặc mã phiên bản khôi phục.")
    pdir = Path(projects_dir) / pid
    snap_path = pdir / ".history" / f"{safe_sid}.json"
    snap = _read_json_safe(snap_path)
    files_blob = snap.get("files") if isinstance(snap.get("files"), dict) else None
    if not snap or not files_blob:
        raise ValueError(f"Không tìm thấy bản sao lưu '{safe_sid}' cho dự án {pid}.")

    with _MODULE_LOCK:
        _snapshot_project_module(pdir, actor=actor, reason=f"before_rollback:{safe_sid}")
        for fname in ("manifest.json", "knowledge_manual.md", "voice_learned.md", "ads_playbook.md"):
            if fname in files_blob and isinstance(files_blob[fname], str):
                (pdir / fname).write_text(files_blob[fname], encoding="utf-8")

        restored_man = _read_json_safe(pdir / "manifest.json")
        if restored_man:
            save_meta_project(
                {**restored_man, "project_id": pid},
                projects_path=meta_projects_path,
                activity_store=activity_store or DEFAULT_AI_ACTIVITY_PATH,
            )
        kdir = Path(knowledge_dir)
        kdir.mkdir(parents=True, exist_ok=True)
        if "voice_learned.md" in files_blob:
            (kdir / f"{pid}.md").write_text(files_blob["voice_learned.md"], encoding="utf-8")
        if "ads_playbook.md" in files_blob:
            (kdir / f"{pid}_ads_skill.md").write_text(files_blob["ads_playbook.md"], encoding="utf-8")

    record_ai_activity(
        "project_module_rollback",
        actor=actor or "Staff / Operator",
        access="write",
        status="OK",
        summary=f"Khôi phục cấu hình Dự án {pid} về bản sao lưu {safe_sid}",
        metadata={"project_id": pid, "snapshot_id": safe_sid},
        store_path=activity_store or DEFAULT_AI_ACTIVITY_PATH,
    )
    return {
        "ok": True,
        "restored_snapshot_id": safe_sid,
        "module": get_project_module(
            pid,
            projects_dir=projects_dir,
            knowledge_dir=knowledge_dir,
            meta_projects_path=meta_projects_path,
        ),
    }


def get_project_module(
    project_id: str,
    *,
    projects_dir: Path | None = None,
    knowledge_dir: Path | None = None,
    meta_projects_path: Path | None = None,
) -> dict[str, Any]:
    projects_dir = Path(projects_dir) if projects_dir is not None else DEFAULT_PROJECTS_DIR
    knowledge_dir = Path(knowledge_dir) if knowledge_dir is not None else DEFAULT_PROJECT_KNOWLEDGE_DIR
    meta_projects_path = Path(meta_projects_path) if meta_projects_path is not None else DEFAULT_META_PROJECTS_PATH
    pid = _slugify_project_id(project_id)
    pdir = projects_dir / pid
    manifest = _read_json_safe(pdir / "manifest.json")
    if not manifest:
        mp_doc = _read_json_safe(Path(meta_projects_path))
        for item in mp_doc.get("projects") or []:
            if isinstance(item, dict) and str(item.get("project_id") or "").strip().lower() == pid:
                manifest = dict(item)
                break

    mk = str(manifest.get("model") or "HYBRID").strip().upper()
    bp = get_model_blueprint(mk)
    manual_path = pdir / "knowledge_manual.md"
    voice_path = pdir / "voice_learned.md"
    playbook_path = pdir / "ads_playbook.md"
    legacy_voice = Path(knowledge_dir) / f"{pid}.md"
    legacy_skill = Path(knowledge_dir) / f"{pid}_ads_skill.md"

    manual_md = manual_path.read_text(encoding="utf-8", errors="ignore") if manual_path.is_file() else ""
    if voice_path.is_file():
        voice_md = voice_path.read_text(encoding="utf-8", errors="ignore")
    elif legacy_voice.is_file():
        voice_md = legacy_voice.read_text(encoding="utf-8", errors="ignore")
    else:
        voice_md = ""

    if playbook_path.is_file():
        playbook_md = playbook_path.read_text(encoding="utf-8", errors="ignore")
    elif legacy_skill.is_file():
        playbook_md = legacy_skill.read_text(encoding="utf-8", errors="ignore")
    else:
        playbook_md = ""

    return {
        "project_id": pid,
        "name": str(manifest.get("name") or pid),
        "model": mk,
        "blueprint": {
            "label": bp["label"],
            "kpi_focus": bp["kpi_focus"],
            "capi_event_name": bp["capi_event_name"],
            "default_objective": bp["default_objective"],
        },
        "geo_mode": resolve_project_geo_mode(manifest, model_kind=mk),
        "manifest": manifest,
        "module_dir": str(pdir),
        "files": {
            "manifest": (pdir / "manifest.json").is_file(),
            "knowledge_manual": manual_path.is_file(),
            "voice_learned": voice_path.is_file() or legacy_voice.is_file(),
            "ads_playbook": playbook_path.is_file() or legacy_skill.is_file(),
        },
        "knowledge_manual_md": manual_md,
        "voice_learned_md": voice_md,
        "ads_playbook_md": playbook_md,
        "history": list_project_module_history(pid, projects_dir=projects_dir),
    }


def list_project_modules(
    *,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    knowledge_dir: Path = DEFAULT_PROJECT_KNOWLEDGE_DIR,
    meta_projects_path: Path = DEFAULT_META_PROJECTS_PATH,
) -> dict[str, Any]:
    from ads_core.cockpit_service import list_meta_projects

    projects = list_meta_projects(projects_path=meta_projects_path)
    seen: set[str] = set()
    modules: list[dict[str, Any]] = []
    for p in projects:
        pid = str(p.get("project_id") or "").strip().lower()
        if not pid or pid in seen:
            continue
        seen.add(pid)
        modules.append(
            get_project_module(
                pid,
                projects_dir=projects_dir,
                knowledge_dir=knowledge_dir,
                meta_projects_path=meta_projects_path,
            )
        )
    if Path(projects_dir).is_dir():
        for child in sorted(Path(projects_dir).iterdir()):
            if child.is_dir() and child.name not in seen and (child / "manifest.json").is_file():
                seen.add(child.name)
                modules.append(
                    get_project_module(
                        child.name,
                        projects_dir=projects_dir,
                        knowledge_dir=knowledge_dir,
                        meta_projects_path=meta_projects_path,
                    )
                )
    return {
        "ok": True,
        "projects_dir": str(projects_dir),
        "blueprints": {
            k: {
                "label": v["label"],
                "geo_mode": v["geo_mode"],
                "kpi_focus": v["kpi_focus"],
                "capi_event_name": v["capi_event_name"],
                "default_objective": v["default_objective"],
            }
            for k, v in MODEL_BLUEPRINTS.items()
        },
        "modules": modules,
    }


def resolve_project_canned_replies(
    *,
    project_id: str = "",
    model_kind: str = "",
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> list[dict[str, str]]:
    pid = str(project_id or "").strip().lower()
    if pid:
        manifest = _read_json_safe(Path(projects_dir) / pid / "manifest.json")
        custom = manifest.get("canned_replies")
        if isinstance(custom, list) and custom:
            return [
                {
                    "id": str(x.get("id") or f"{pid}_canned_{idx+1}"),
                    "title": str(x.get("title") or "Mẫu trả lời"),
                    "category": str(x.get("category") or "Dự án"),
                    "text": str(x.get("text") or ""),
                }
                for idx, x in enumerate(custom)
                if isinstance(x, dict) and str(x.get("text") or "").strip()
            ]
        mk = str(manifest.get("model") or model_kind or "HYBRID").strip().upper()
        return [dict(x) for x in get_model_blueprint(mk).get("default_canned_replies") or []]
    mk = str(model_kind or "HYBRID").strip().upper()
    return [dict(x) for x in get_model_blueprint(mk).get("default_canned_replies") or []]


def resolve_project_quick_replies(
    *,
    project_id: str = "",
    model_kind: str = "",
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> list[dict[str, str]]:
    pid = str(project_id or "").strip().lower()
    if pid:
        manifest = _read_json_safe(Path(projects_dir) / pid / "manifest.json")
        custom = manifest.get("quick_replies")
        if isinstance(custom, list) and custom:
            out: list[dict[str, str]] = []
            for idx, x in enumerate(custom[:3]):
                if isinstance(x, dict) and str(x.get("title") or "").strip():
                    out.append({"title": str(x["title"]).strip()[:20], "payload": str(x.get("payload") or f"FLOW_QR_{idx+1}")})
            if out:
                return out
        mk = str(manifest.get("model") or model_kind or "HYBRID").strip().upper()
        return [dict(x) for x in get_model_blueprint(mk).get("default_quick_replies") or []]
    mk = str(model_kind or "HYBRID").strip().upper()
    return [dict(x) for x in get_model_blueprint(mk).get("default_quick_replies") or []]


def resolve_project_ad_targets(
    project_id: str,
    *,
    fallback_account_id: str = "",
    fallback_page_id: str = "",
    meta_projects_path: Path = DEFAULT_META_PROJECTS_PATH,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> dict[str, Any]:
    """Strictly resolve bound ad_account_id, dataset_id, and page_id for a Project before falling back."""
    mod = get_project_module(project_id, projects_dir=projects_dir, meta_projects_path=meta_projects_path)
    man = mod.get("manifest") or {}
    accounts = [str(x).strip() for x in (man.get("ad_account_ids") or []) if str(x).strip()]
    pages = [str(x).strip() for x in (man.get("page_ids") or []) if str(x).strip()]
    pixels = [str(x).strip() for x in (man.get("pixel_ids") or []) if str(x).strip()]
    dataset_id = str(man.get("dataset_id") or (pixels[0] if pixels else "")).strip()
    return {
        "project_id": mod["project_id"],
        "model": mod["model"],
        "geo_mode": mod["geo_mode"],
        "ad_account_id": accounts[0] if accounts else str(fallback_account_id or "").strip(),
        "ad_account_ids": accounts,
        "page_id": pages[0] if pages else str(fallback_page_id or "").strip(),
        "page_ids": pages,
        "dataset_id": dataset_id,
        "pixel_ids": pixels,
        "auto_capi_enabled": bool(man.get("auto_capi_enabled", False)),
    }


AUTO_LEARNED_START = "<!-- AUTO-LEARNED:START -->"
AUTO_LEARNED_END = "<!-- AUTO-LEARNED:END -->"


def _merge_auto_learned_section(
    existing_text: str,
    auto_body: str,
    *,
    auto_prefixes: tuple[str, ...] = (),
    scaffold_markers: tuple[str, ...] = (),
) -> str:
    """Update only the AUTO-LEARNED block while keeping any human-written notes above/below untouched."""
    clean_auto = str(auto_body or "").strip()
    marked_block = f"{AUTO_LEARNED_START}\n{clean_auto}\n{AUTO_LEARNED_END}"
    existing = str(existing_text or "")
    s_idx = existing.find(AUTO_LEARNED_START)
    e_idx = existing.find(AUTO_LEARNED_END)
    if s_idx != -1 and e_idx != -1 and e_idx > s_idx:
        before = existing[:s_idx].rstrip()
        after = existing[e_idx + len(AUTO_LEARNED_END):].strip()
        parts = [p for p in (before, marked_block, after) if p]
        return "\n\n".join(parts) + "\n"

    stripped = existing.strip()
    if not stripped:
        return marked_block + "\n"
    is_auto_scaffold = any(m in stripped for m in scaffold_markers) or any(
        stripped.startswith(pref) for pref in auto_prefixes
    )
    if is_auto_scaffold:
        return marked_block + "\n"
    return f"{stripped}\n\n---\n\n{marked_block}\n"

def sync_learned_files_to_module(
    project_id: str,
    *,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    knowledge_dir: Path = DEFAULT_PROJECT_KNOWLEDGE_DIR,
) -> None:
    """Mirror AI-learned `<pid>.md` & `<pid>_ads_skill.md` into `projects/<pid>/voice_learned.md` & `ads_playbook.md` without wiping human notes."""
    pid = str(project_id or "").strip().lower()
    if not pid:
        return
    pdir = Path(projects_dir) / pid
    pdir.mkdir(parents=True, exist_ok=True)
    kdir = Path(knowledge_dir)
    voice_src = kdir / f"{pid}.md"
    skill_src = kdir / f"{pid}_ads_skill.md"
    if voice_src.is_file():
        voice_dst = pdir / "voice_learned.md"
        existing_v = voice_dst.read_text(encoding="utf-8", errors="ignore") if voice_dst.is_file() else ""
        merged_v = _merge_auto_learned_section(
            existing_v,
            voice_src.read_text(encoding="utf-8", errors="ignore"),
            auto_prefixes=("# Văn phong & Tri thức", "# Giọng văn & Ca chốt Tự học"),
            scaffold_markers=("Chưa có dữ liệu tự học",),
        )
        voice_dst.write_text(merged_v, encoding="utf-8")
    if skill_src.is_file():
        pb_dst = pdir / "ads_playbook.md"
        existing_p = pb_dst.read_text(encoding="utf-8", errors="ignore") if pb_dst.is_file() else ""
        merged_p = _merge_auto_learned_section(
            existing_p,
            skill_src.read_text(encoding="utf-8", errors="ignore"),
            auto_prefixes=("# Skill Tự học Phân tích & Chỉnh Camp", "# Playbook Chạy Ads"),
            scaffold_markers=("Rule mặc định:",),
        )
        pb_dst.write_text(merged_p, encoding="utf-8")


def create_or_update_project_module(
    payload: dict[str, Any],
    *,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    knowledge_dir: Path = DEFAULT_PROJECT_KNOWLEDGE_DIR,
    meta_projects_path: Path = DEFAULT_META_PROJECTS_PATH,
    activity_store: Path | None = None,
) -> dict[str, Any]:
    """Create/update an isolated 4-file Project Module and sync it with `.web_state/meta_projects.json`."""
    from ads_core.cockpit_service import DEFAULT_AI_ACTIVITY_PATH, save_meta_project

    if not isinstance(payload, dict) or not str(payload.get("name") or payload.get("project_id") or "").strip():
        raise ValueError("Cần nhập Tên dự án để tạo/cập nhật Module Dự án.")

    name = str(payload.get("name") or payload.get("project_id") or "").strip()
    pid = _slugify_project_id(str(payload.get("project_id") or name))
    mk = str(payload.get("model") or "HYBRID").strip().upper()
    if mk not in MODEL_BLUEPRINTS:
        mk = "HYBRID"
    bp = get_model_blueprint(mk)

    actor_label = str(payload.get("actor") or "Staff / Operator").strip()[:80]
    with _MODULE_LOCK:
        pdir = Path(projects_dir) / pid
        pdir.mkdir(parents=True, exist_ok=True)
        existing_man = _read_json_safe(pdir / "manifest.json")
        if existing_man or (pdir / "knowledge_manual.md").is_file() or (pdir / "ads_playbook.md").is_file():
            _snapshot_project_module(pdir, actor=actor_label, reason="module_save")

        geo_mode = str(payload.get("geo_mode") or existing_man.get("geo_mode") or bp["geo_mode"]).strip().lower()
        if geo_mode not in {"locked_radius", "nationwide"}:
            geo_mode = bp["geo_mode"]

        save_payload = {
            **existing_man,
            **payload,
            "project_id": pid,
            "name": name,
            "model": mk,
            "geo_mode": geo_mode,
        }
        saved_meta = save_meta_project(
            save_payload,
            projects_path=meta_projects_path,
            activity_store=activity_store or DEFAULT_AI_ACTIVITY_PATH,
        )
        canonical_entry = dict(saved_meta["project"])

        pixels = list(canonical_entry.get("pixel_ids") or [])
        dataset_id = str(payload.get("dataset_id") or existing_man.get("dataset_id") or (pixels[0] if pixels else "")).strip()
        if dataset_id and dataset_id not in pixels:
            pixels.insert(0, dataset_id)
            canonical_entry["pixel_ids"] = pixels

        manifest = {
            **existing_man,
            **canonical_entry,
            "geo_mode": geo_mode,
            "dataset_id": dataset_id,
            "kpi_focus": str(payload.get("kpi_focus") or existing_man.get("kpi_focus") or bp["kpi_focus"]),
            "capi_event_name": str(payload.get("capi_event_name") or existing_man.get("capi_event_name") or bp["capi_event_name"]),
            "auto_reply_enabled": bool(payload.get("auto_reply_enabled", existing_man.get("auto_reply_enabled", True))),
            "auto_capi_enabled": bool(payload.get("auto_capi_enabled", existing_man.get("auto_capi_enabled", False))),
            "sales_profile": canonical_entry.get("sales_profile") or existing_man.get("sales_profile") or bp["sales_profile"],
            "canned_replies": payload.get("canned_replies") if isinstance(payload.get("canned_replies"), list) else (existing_man.get("canned_replies") or bp["default_canned_replies"]),
            "quick_replies": payload.get("quick_replies") if isinstance(payload.get("quick_replies"), list) else (existing_man.get("quick_replies") or bp["default_quick_replies"]),
            **( {"hub_database": payload.get("hub_database") if isinstance(payload.get("hub_database"), dict) else existing_man.get("hub_database")} if (isinstance(payload.get("hub_database"), dict) or isinstance(existing_man.get("hub_database"), dict)) else {} ),
            "updated_at": _utc_now_iso(),
        }
        _write_json_atomic(pdir / "manifest.json", manifest)

        manual_path = pdir / "knowledge_manual.md"
        if "knowledge_manual_md" in payload and payload["knowledge_manual_md"] is not None:
            manual_path.write_text(str(payload["knowledge_manual_md"]).strip() + "\n", encoding="utf-8")
        elif not manual_path.is_file():
            manual_path.write_text(bp["knowledge_template"].format(name=name), encoding="utf-8")

        voice_path = pdir / "voice_learned.md"
        playbook_path = pdir / "ads_playbook.md"
        has_voice_override = "voice_learned_md" in payload and payload["voice_learned_md"] is not None
        has_pb_override = "ads_playbook_md" in payload and payload["ads_playbook_md"] is not None
        if not (has_voice_override and has_pb_override):
            sync_learned_files_to_module(pid, projects_dir=projects_dir, knowledge_dir=knowledge_dir)

        if has_voice_override:
            v_txt = str(payload["voice_learned_md"]).strip() + "\n"
            voice_path.write_text(v_txt, encoding="utf-8")
            Path(knowledge_dir).mkdir(parents=True, exist_ok=True)
            (Path(knowledge_dir) / f"{pid}.md").write_text(v_txt, encoding="utf-8")
        elif not voice_path.is_file():
            voice_path.write_text(
                f"# Giọng văn & Ca chốt Tự học — {name}\n\n- Chưa có dữ liệu tự học (sẽ tự cập nhật sau khi quét Inbox).\n",
                encoding="utf-8",
            )

        if has_pb_override:
            pb_txt = str(payload["ads_playbook_md"]).strip() + "\n"
            playbook_path.write_text(pb_txt, encoding="utf-8")
            Path(knowledge_dir).mkdir(parents=True, exist_ok=True)
            (Path(knowledge_dir) / f"{pid}_ads_skill.md").write_text(pb_txt, encoding="utf-8")
        elif not playbook_path.is_file():
            playbook_path.write_text(
                f"# Playbook Chạy Ads — {name}\n\n- Mô hình: `{mk}` · KPI: `{bp['kpi_focus']}` · Geo: `{geo_mode}`\n- Rule mặc định: {bp['default_objective']}\n",
                encoding="utf-8",
            )

    return {
        "ok": True,
        "module": get_project_module(
            pid,
            projects_dir=projects_dir,
            knowledge_dir=knowledge_dir,
            meta_projects_path=meta_projects_path,
        ),
        "projects": saved_meta["projects"],
    }
