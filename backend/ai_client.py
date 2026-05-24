import json
import requests

from config import settings
from template_loader import build_schema_prompt_section


def detect_image_mime(content: bytes, content_type: str | None = None) -> str:
    if content_type and content_type.startswith("image/"):
        return content_type
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _parse_json_response(raw: str) -> dict:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        clean = raw.strip()
        if clean.startswith("```json"):
            clean = clean[7:]
        elif clean.startswith("```"):
            clean = clean[3:]
        if clean.endswith("```"):
            clean = clean[:-3]
        return json.loads(clean.strip())


def _build_system_prompt(template_name: str) -> str:
    schema_section = build_schema_prompt_section(template_name)
    return (
        "너는 미디어위키 문서 작성 어시스턴트야. "
        f"주어진 사진(최대 4장)과 글, 그리고 사용자의 지시사항을 분석하여 '{template_name}' 틀(Template)에 들어갈 변수 값을 추출해. "
        "응답은 반드시 마크다운 코드 블록 없이 순수한 JSON 형식으로만 작성해. "
        "필수 최상위 키: "
        "1. 'title' (문서 제목), "
        "2. 'fields' (틀 항목 key-value 딕셔너리). "
        f"\n{schema_section}"
    )


def _call_openrouter(messages: list) -> str:
    headers = {
        "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
        "HTTP-Referer": "https://github.com/autodocs",
        "X-Title": "AutoDocs MediaWiki Bot",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.AI_MODEL,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=120,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def extract_template_fields(
    text: str,
    template_name: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
) -> dict:
    """OpenRouter API로 틀 필드를 추출합니다. JSON 파싱 실패 시 1회 재시도합니다."""
    settings.validate_openrouter_key()

    user_text = f"원본 내용:\n{text}\n"
    if instruction:
        user_text += f"\n추가 지시사항:\n{instruction}\n"

    content_array: list[dict] = [{"type": "text", "text": user_text}]
    for image in images or []:
        mime = image.get("mime", "image/jpeg")
        b64 = image["base64"]
        content_array.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            }
        )

    messages = [
        {"role": "system", "content": _build_system_prompt(template_name)},
        {"role": "user", "content": content_array},
    ]

    raw = _call_openrouter(messages)
    try:
        return _parse_json_response(raw)
    except json.JSONDecodeError:
        repair_messages = messages + [
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": "이전 응답이 유효한 JSON이 아닙니다. 마크다운 없이 순수 JSON만 다시 출력하세요.",
            },
        ]
        repaired = _call_openrouter(repair_messages)
        return _parse_json_response(repaired)
