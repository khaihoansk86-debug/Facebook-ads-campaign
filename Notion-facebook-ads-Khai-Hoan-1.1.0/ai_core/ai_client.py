import os
import json
import logging

logger = logging.getLogger(__name__)

GEMINI_NETWORK_BLOCKED_MESSAGE = (
    "Máy chạy backend không thể kết nối Gemini qua HTTPS. "
    "Hãy khởi động server bằng run_web_lan.bat ngoài Codex và kiểm tra "
    "Windows Firewall/antivirus cho phép Python truy cập TCP 443."
)


def _friendly_ai_error(error: Exception) -> str:
    details = str(error)
    if "WinError 10013" in details or "forbidden by its access permissions" in details:
        return GEMINI_NETWORK_BLOCKED_MESSAGE
    return f"Lỗi gọi Gemini API: {details}"


def _is_blocked_network_error(error: Exception) -> bool:
    details = str(error).casefold()
    return (
        "winerror 10013" in details
        or "forbidden by its access permissions" in details
        or "unable to connect to the remote server" in details
    )


def _offline_chat_response() -> dict:
    return {
        "message": (
            "Copilot đang ở chế độ ngoại tuyến vì máy chủ chưa kết nối được Gemini. "
            "Bạn vẫn có thể mở Kiến thức nhanh để xem quy tắc Meta Ads đã duyệt; "
            "Copilot sẽ không tự điền flow hoặc thay đổi kế hoạch khi chưa có AI thật."
        ),
        "action": "CHAT",
        "payload": {"offline": True},
    }


def _candidate_text(result: dict) -> tuple[str, str]:
    """Join every text part from the first Gemini candidate."""
    candidates = result.get("candidates") if isinstance(result, dict) else None
    candidate = candidates[0] if isinstance(candidates, list) and candidates else {}
    content = candidate.get("content") if isinstance(candidate, dict) else {}
    parts = content.get("parts") if isinstance(content, dict) else []
    text = "".join(
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict) and part.get("text") is not None
    ).strip()
    finish_reason = str(candidate.get("finishReason") or "").strip().upper()
    return text, finish_reason


def _parse_structured_json(text: str) -> dict:
    """Parse a JSON object even when Gemini surrounds it with prose or fences."""
    normalized = str(text or "").strip()
    if not normalized:
        raise ValueError("Gemini không trả về nội dung JSON.")

    candidates = [normalized]
    if "```" in normalized:
        fenced_parts = normalized.split("```")
        for index in range(1, len(fenced_parts), 2):
            fenced = fenced_parts[index].strip()
            first_line, separator, remainder = fenced.partition("\n")
            if separator and first_line.strip().casefold() in {"json", "application/json"}:
                fenced = remainder.strip()
            if fenced:
                candidates.insert(0, fenced)

    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        for index, character in enumerate(candidate):
            if character != "{":
                continue
            try:
                parsed, _end = decoder.raw_decode(candidate, index)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed

    raise ValueError("Gemini trả về dữ liệu không đúng cấu trúc JSON.")

class AIClient:
    def __init__(self):
        self.api_key = os.environ.get('AI_API_KEY')
        configured_model = os.environ.get('GEMINI_MODEL', '').strip()
        # Google đã ngừng gemini-2.0-flash và gemini-3.6-flash hay nghẽn 503; dùng gemini-3-flash-preview ổn định hơn.
        if configured_model in {'', 'gemini-flash-latest', 'gemini-2.0-flash', 'gemini-3.6-flash'}:
            configured_model = 'gemini-3-flash-preview'
        self.model = configured_model
        if not self.api_key or self.api_key == 'your_openai_or_gemini_key_here':
            logger.warning("AI_API_KEY chưa được cấu hình. Hệ thống AI đang chạy ở chế độ giả lập (Mock).")
            self.mock_mode = True
        else:
            self.mock_mode = False

    def call_ai_structured(self, system_prompt: str, user_prompt: str, expected_schema: dict = None) -> dict:
        """
        Gọi API LLM và ép nhả kết quả dạng JSON theo expected_schema.
        Trong giai đoạn này, hàm sẽ trả về Mock Data nếu chưa có API Key thật.
        """
        if self.mock_mode:
            logger.info(f"[MOCK AI] Đang xử lý yêu cầu: {user_prompt[:50]}...")
            return {
                "status": "success",
                "mock_response": "Đây là kết quả giả lập từ AI. Hãy điền AI_API_KEY thật vào .env để gọi LLM thật.",
                "parsed_intent": "create_funnel"
            }

        import urllib.request
        import urllib.error

        full_prompt = f"SYSTEM INSTRUCTION:\n{system_prompt}\n\nUSER REQUEST:\n{user_prompt}"
        if expected_schema:
            full_prompt += f"\n\nBạn BẮT BUỘC phải trả về KẾT QUẢ DƯỚI DẠNG JSON với cấu trúc sau:\n{json.dumps(expected_schema, ensure_ascii=False)}"
        else:
            full_prompt += "\n\nBạn BẮT BUỘC phải trả về kết quả dưới dạng JSON hợp lệ."

        data = {
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "maxOutputTokens": 4096,
                "temperature": 0.2
            }
        }
        if expected_schema:
            data["generationConfig"]["responseJsonSchema"] = expected_schema

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        headers = {'Content-Type': 'application/json'}

        try:
            req = urllib.request.Request(url, data=json.dumps(data).encode('utf-8'), headers=headers, method='POST')
            result = None
            last_http_error = None
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=45) as response:
                        result = json.loads(response.read().decode('utf-8'))
                    break
                except urllib.error.HTTPError as exc:
                    last_http_error = exc
                    if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                        body = exc.read().decode('utf-8', errors='replace')[:800]
                        raise RuntimeError(f"Gemini HTTP {exc.code}: {body}") from exc
                    import time
                    time.sleep(2 ** attempt)
            if result is None and last_http_error:
                raise RuntimeError(f"Gemini HTTP {last_http_error.code}") from last_http_error
            if result is None:
                raise RuntimeError("Gemini không trả về dữ liệu.")

            text, finish_reason = _candidate_text(result)
            try:
                return _parse_structured_json(text)
            except ValueError:
                logger.warning(
                    "Gemini structured response không hợp lệ (finish_reason=%s, chars=%s).",
                    finish_reason or "UNKNOWN",
                    len(text),
                )
                if finish_reason in {"MAX_TOKENS", "LENGTH"}:
                    return {
                        "error": (
                            "Phản hồi Gemini quá dài và đã bị cắt. Hãy gửi lại yêu cầu ngắn hơn; "
                            "hệ thống chưa thay đổi kế hoạch."
                        )
                    }
                return {
                    "error": (
                        "Gemini trả về dữ liệu không đúng cấu trúc. Hãy gửi lại yêu cầu; "
                        "hệ thống chưa thay đổi kế hoạch."
                    )
                }
        except Exception as e:
            logger.error("Lỗi gọi Gemini API: %s", str(e))
            if expected_schema and _is_blocked_network_error(e):
                logger.warning("Gemini bị chặn mạng; chuyển Copilot sang chế độ ngoại tuyến an toàn.")
                return _offline_chat_response()
            return {"error": _friendly_ai_error(e)}

    def analyze_creative(self, urls: list[str]) -> dict:
        if self.mock_mode:
            return {"type": "carousel", "reasoning": "Mock mode: Phân tích giả lập do chưa có API key."}

        import urllib.request
        import base64

        parts = [{"text": "Bạn là chuyên gia phân tích hình ảnh quảng cáo Spa/Thẩm mỹ. Hãy xem các bức ảnh sau của một bài viết. Phân loại bài viết này. TRẢ VỀ ĐÚNG JSON: {\"type\": \"before_after\" | \"carousel\" | \"procedure\" | \"real_case\" | \"brand_trend\" | \"unknown\", \"reasoning\": \"Lý do (tiếng Việt)\"}"}]

        for url in urls[:10]:
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    img_data = resp.read()
                    b64 = base64.b64encode(img_data).decode('utf-8')
                    parts.append({
                        "inlineData": {
                            "mimeType": "image/jpeg",
                            "data": b64
                        }
                    })
            except Exception as e:
                logger.warning(f"Failed to fetch image for AI: {url} - {e}")

        data = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json"
            }
        }

        url_api = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        headers = {'Content-Type': 'application/json'}
        try:
            req = urllib.request.Request(url_api, data=json.dumps(data).encode('utf-8'), headers=headers, method='POST')
            with urllib.request.urlopen(req) as response:
                result = json.loads(response.read().decode('utf-8'))
                text = result.get('candidates', [{}])[0].get('content', {}).get('parts', [{}])[0].get('text', '')
                text = text.strip()
                if text.startswith("```json"): text = text[7:]
                if text.endswith("```"): text = text[:-3]
                text = text.strip()

                parsed = json.loads(text)

                # Tính toán chi phí API
                usage = result.get("usageMetadata", {})
                prompt_tokens = usage.get("promptTokenCount", 0)
                completion_tokens = usage.get("candidatesTokenCount", 0)
                total_tokens = usage.get("totalTokenCount", 0)

                cost_usd = (prompt_tokens * 0.000000075) + (completion_tokens * 0.00000030)
                cost_vnd = cost_usd * 25400

                parsed["usage"] = {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                    "cost_usd": round(cost_usd, 6),
                    "cost_vnd": round(cost_vnd, 2)
                }
                return parsed
        except Exception as e:
            import urllib.error
            error_details = str(e)
            if isinstance(e, urllib.error.HTTPError):
                try:
                    error_details += " - " + e.read().decode('utf-8')
                except:
                    pass
            logger.error(f"Lỗi AI analyze_creative: {error_details}")
            return {"type": "error", "reasoning": error_details, "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost_usd": 0, "cost_vnd": 0}}
