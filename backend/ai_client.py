import json
import requests

from config import settings
from template_loader import build_field_prompt_section


def detect_image_mime(content: bytes, content_type: str | None = None) -> str:
    """바이트 시그니처와 Content-Type으로 이미지 MIME을 판별한다."""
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
    """AI 응답 문자열에서 JSON 객체를 파싱한다."""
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


def _build_system_prompt(template_name: str, templatedata: dict | None = None, has_images: bool = False) -> str:
    """틀 필드 추출용 OpenRouter 시스템 프롬프트를 생성한다."""
    schema_section = build_field_prompt_section(template_name, templatedata)

    image_instruction = ""
    if has_images:
        image_instruction = (
            "사진이 제공되어 있으므로, body_wikitext 본문의 적절한 위치마다 "
            "[[파일:이미지1.jpg|thumb|설명]], [[파일:이미지2.jpg|thumb|설명]] 형식으로 "
            "사진을 삽입해. 파일명(이미지1.jpg 등)은 임시 이름이며 사용자가 실제 위키 업로드 후 변경한다. "
        )

    return (
        "너는 미디어위키 문서 작성 어시스턴트야. "
        f"주어진 사진(최대 4장)과 글을 종합적으로 분석하여 '{template_name}' 틀(Template)에 들어갈 변수 값과 문서 본문을 작성해. "
        "사용자 입력 텍스트를 그대로 복사하지 말고, 사진에서 확인되는 정보와 함께 검토해 백과사전식 문장으로 재구성해. "
        "대표 이미지(틀의 사진 필드)는 사용자가 별도로 업로드하므로 fields의 사진·image 관련 키는 비워 둬. "
        "사진이나 텍스트만으로 확인되지 않는 내용은 단정하지 말고, 불확실한 값은 fields에서 생략하거나 빈 문자열로 둬. "
        "본문은 MediaWiki 위키텍스트로 작성하고, 문서 최상단 틀은 시스템이 별도로 붙이므로 body_wikitext에는 틀 호출을 포함하지 마. "
        "body_wikitext는 반드시 미디어위키 == 섹션 == 문법을 사용해 최소 2개 단락으로 구성해. "
        "예: '== 개요 ==\\n제품 설명...\\n\\n== 특징 ==\\n주요 특징...' 형식. "
        "각 섹션에 충분한 내용(2문장 이상)을 채워야 해. "
        f"{image_instruction}"
        "응답은 반드시 마크다운 코드 블록 없이 순수한 JSON 형식으로만 작성해. "
        "필수 최상위 키: "
        "1. 'title' (문서 제목, 사용자가 별도로 지정할 수 있음), "
        "2. 'fields' (틀 항목 key-value 딕셔너리 — 키는 아래 가이드의 이름과 정확히 일치), "
        "3. 'body_wikitext' (사진과 텍스트를 종합해 작성한 문서 본문 위키텍스트, 최소 == 섹션 == 2개 포함). "
        f"\n{schema_section}"
    )


def _call_openrouter(messages: list) -> str:
    """OpenRouter Chat Completions API를 호출해 응답 텍스트를 받는다."""
    headers = {
        "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
        "HTTP-Referer": "https://github.com/wiki-ai-extension",
        "X-Title": "Wiki AI Extension Bot",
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
    """OpenRouter로 틀 필드와 본문 위키텍스트 JSON을 생성한다."""
    settings.validate_openrouter_key()

    user_parts: list[str] = []
    if text.strip():
        user_parts.append(f"원본 내용:\n{text.strip()}\n")
    if instruction:
        user_parts.append(f"추가 지시사항:\n{instruction}\n")
    if not user_parts and images:
        user_parts.append(
            "별도 텍스트 없이 제공된 사진만을 분석하여 틀 필드와 문서 본문을 작성해.\n"
        )
    user_text = "\n".join(user_parts)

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
        {"role": "system", "content": _build_system_prompt(template_name, templatedata, has_images=bool(images))},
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
                "content": "이전 응답이 유효한 JSON이 아닙니다. title, fields, body_wikitext 키를 가진 순수 JSON만 다시 출력하세요.",
            },
        ]
        repaired = _call_openrouter(repair_messages)
        return _parse_json_response(repaired)


def _build_append_system_prompt() -> str:
    """기존 문서에 내용 추가용 시스템 프롬프트를 생성한다."""
    return (
        "너는 미디어위키 문서 편집 어시스턴트야. "
        "사용자가 기존 위키 문서에 새로운 사진과 텍스트를 추가하려고 해. "
        "기존 문서의 wikitext가 주어지면, 새로운 정보를 기존 문서의 맥락과 스타일에 맞게 통합해. "
        "기존 내용을 삭제하거나 크게 변경하지 말고, 적절한 위치에 새 내용을 추가해. "
        "업데이트된 문서가 == 섹션 == 문법 기준으로 최소 2개 단락을 갖도록 해. "
        "기존 문서에 섹션이 없으면 '== 개요 ==' 와 '== 추가 정보 ==' 등을 만들어라. "
        "새 이미지는 [[파일:이미지N.jpg|thumb|설명]] 형식으로 본문 적절한 위치에 삽입해. "
        "인포박스 틀의 필드값도 새 정보로 업데이트가 필요하면 반영해. "
        "응답은 마크다운 코드 블록 없이 순수 JSON만: "
        '{"updated_wikitext": "... 전체 업데이트된 wikitext ...", '
        '"append_section": "... 새로 추가된 부분만 ...", '
        '"summary": "... 변경 요약 ..."}'
    )


def append_to_existing_page(
    existing_wikitext: str,
    text: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
) -> dict:
    """OpenRouter로 기존 문서에 추가할 위키텍스트 섹션을 생성한다."""
    settings.validate_openrouter_key()

    user_text = (
        f"=== 기존 문서 wikitext ===\n{existing_wikitext}\n\n"
        f"=== 추가할 내용 ===\n{text}\n"
    )
    if instruction:
        user_text += f"\n=== 추가 지시사항 ===\n{instruction}\n"
    if images:
        user_text += f"\n=== 새 이미지 {len(images)}장 ===\n"
        for i, img in enumerate(images):
            user_text += f"- 이미지 {i+1}: upload_{i+1}.jpg\n"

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
        {"role": "system", "content": _build_append_system_prompt()},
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
                "content": "이전 응답이 유효한 JSON이 아닙니다. updated_wikitext, append_section, summary 키를 가진 순수 JSON만 다시 출력하세요.",
            },
        ]
        data = _parse_json_response(_call_openrouter(repair_messages))

    if "append_section" not in data:
        raise ValueError("AI 응답에 append_section이 없습니다.")
    return data


def _build_dc_wiki_prompt(template_name: str | None = None, templatedata: dict | None = None) -> str:
    """디시 글→위키 변환용 시스템 프롬프트를 생성한다."""
    base = (
        "너는 디시인사이드 갤러리 글을 미디어위키 문서로 변환하는 편집자다. "
        "구어체, 갤러리 은어, 욕설, 디시콘 잔재는 제거하거나 백과사전체로 순화한다. "
        "비교·실험·정리 글은 == 섹션 ==, bullet, wikitable을 적절히 사용한다. "
        "본문 [IMAGE:n] 마커 위치에 [[파일:파일명|설명]] 형식을 넣어라. "
        "파일명은 첨부파일 목록이 있으면 그 이름을, 없으면 dc_image_{n+1}.jpg 형식을 사용한다. "
        "문서 맨 아래 == 출처 == 섹션을 반드시 포함하고 원문 URL, 갤러리명, 작성자, 작성일을 적어라. "
    )
    if template_name:
        schema_section = build_field_prompt_section(template_name, templatedata)
        base += (
            f"\n추가로, '{template_name}' 틀(Template)에 들어갈 필드도 추출해라. "
            "글과 이미지에서 확인 가능한 정보만 필드에 넣고 불확실하면 빈 문자열로 둬. "
            "응답 JSON에 'fields' 키를 추가해라. "
            f"\n{schema_section}\n"
            "응답은 마크다운 코드 블록 없이 순수 JSON만: "
            '{"title": "...", "fields": {...}, "wikitext": "... (틀 호출 없이 본문만) ...", "summary": "..."}'
        )
    else:
        base += (
            "응답은 마크다운 코드 블록 없이 순수 JSON만: "
            '{"title": "...", "wikitext": "...", "summary": "..."}'
        )
    return base


def transform_dc_post_to_wiki(
    post,
    images: list[dict] | None = None,
    instruction: str | None = None,
    template_name: str | None = None,
    templatedata: dict | None = None,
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
        {"role": "system", "content": _build_dc_wiki_prompt(template_name, templatedata)},
        {"role": "user", "content": content_array},
    ]

    raw = _call_openrouter(messages)
    try:
        data = _parse_json_response(raw)
    except json.JSONDecodeError:
        repair_key_hint = "title, fields, wikitext, summary" if template_name else "title, wikitext, summary"
        repair_messages = messages + [
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": f"이전 응답이 유효한 JSON이 아닙니다. {repair_key_hint} 키를 가진 순수 JSON만 다시 출력하세요.",
            },
        ]
        data = _parse_json_response(_call_openrouter(repair_messages))

    if "wikitext" not in data or "title" not in data:
        raise ValueError("AI 응답에 title 또는 wikitext가 없습니다.")
    return data
