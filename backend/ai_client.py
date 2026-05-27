import json
import requests

from config import settings
from template_loader import build_field_prompt_section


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


def _build_system_prompt(template_name: str, templatedata: dict | None = None) -> str:
    schema_section = build_field_prompt_section(template_name, templatedata)
    return (
        "너는 미디어위키 문서 작성 어시스턴트야. "
        f"주어진 사진(최대 4장)과 글, 그리고 사용자의 지시사항을 분석하여 '{template_name}' 틀(Template)에 들어갈 변수 값을 추출해. "
        "응답은 반드시 마크다운 코드 블록 없이 순수한 JSON 형식으로만 작성해. "
        "필수 최상위 키: "
        "1. 'title' (문서 제목, 사용자가 별도로 지정할 수 있음), "
        "2. 'fields' (틀 항목 key-value 딕셔너리 — 키는 아래 가이드의 이름과 정확히 일치). "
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
    if not response.ok:
        body_snippet = (response.text or "")[:500].replace("\n", " ")
        retry_after = response.headers.get("Retry-After") or response.headers.get("X-RateLimit-Reset")
        detail = f"HTTP {response.status_code} from OpenRouter"
        if retry_after:
            detail += f" (Retry-After={retry_after})"
        detail += f" — {body_snippet}" if body_snippet else ""
        http_err = requests.HTTPError(detail, response=response)
        raise http_err
    return response.json()["choices"][0]["message"]["content"]


def extract_template_fields(
    text: str,
    template_name: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
    templatedata: dict | None = None,
) -> dict:
    """OpenRouter API로 틀 필드를 추출합니다. JSON 파싱 실패 시 1회 재시도합니다.
    templatedata가 주어지면 그 파라미터 정의를 프롬프트에 활용합니다.
    """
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
        {"role": "system", "content": _build_system_prompt(template_name, templatedata)},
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


def _build_dc_wiki_prompt() -> str:
    return (
        "너는 디시인사이드 갤러리 글을 미디어위키 문서로 변환하는 편집자다. "
        "구어체, 갤러리 은어, 욕설, 디시콘 잔재는 제거하거나 백과사전체로 순화한다. "
        "비교·실험·정리 글은 == 섹션 ==, bullet, wikitable을 적절히 사용한다. "
        "본문 [IMAGE:n] 마커 위치에 [[파일:파일명|설명]] 형식을 넣어라. "
        "파일명은 첨부파일 목록이 있으면 그 이름을, 없으면 dc_image_{n+1}.jpg 형식을 사용한다. "
        "문서 맨 아래 == 출처 == 섹션을 반드시 포함하고 원문 URL, 갤러리명, 작성자, 작성일을 적어라. "
        "응답은 마크다운 코드 블록 없이 순수 JSON만: "
        '{"title": "...", "wikitext": "...", "summary": "..."}'
    )


def transform_dc_post_to_wiki(
    post,
    images: list[dict] | None = None,
    instruction: str | None = None,
) -> dict:
    """디시 글을 위키 문서 JSON으로 변환합니다."""
    settings.validate_openrouter_key()

    attachments = ", ".join(post.attachments) if post.attachments else "없음"
    user_text = (
        f"=== 원문 메타 ===\n"
        f"갤러리: {post.gallery_name} ({post.gallery_id})\n"
        f"작성자: {post.author or '알 수 없음'}\n"
        f"작성일: {post.posted_at or '알 수 없음'}\n"
        f"원문 URL: {post.source_url}\n\n"
        f"=== 본문 ([IMAGE:n]은 이미지 위치) ===\n"
        f"{post.body_text}\n\n"
        f"=== 첨부파일 ===\n"
        f"{attachments}\n"
    )
    if instruction:
        user_text += f"\n=== 추가 지시 ===\n{instruction}\n"

    if images:
        user_text += "\n=== 이미지 매핑 ===\n"
        for image in images:
            user_text += (
                f"- [IMAGE:{image['order']}] → 파일명 {image.get('filename', 'unknown')}\n"
            )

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
        {"role": "system", "content": _build_dc_wiki_prompt()},
        {"role": "user", "content": content_array},
    ]

    raw = _call_openrouter(messages)
    try:
        data = _parse_json_response(raw)
    except json.JSONDecodeError:
        repair_messages = messages + [
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": "이전 응답이 유효한 JSON이 아닙니다. title, wikitext, summary 키를 가진 순수 JSON만 다시 출력하세요.",
            },
        ]
        data = _parse_json_response(_call_openrouter(repair_messages))

    if "wikitext" not in data or "title" not in data:
        raise ValueError("AI 응답에 title 또는 wikitext가 없습니다.")
    return data
