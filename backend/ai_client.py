import json
import re
import time

import requests

from config import settings
from job_queue import get_queue_id_for_task
from task_progress import TaskProgress
from template_loader import build_field_prompt_section
from usage_tracker import record_openrouter_call

MODEL_SWITCH_USER_MESSAGE = "모델을 변경합니다"

# 30B급 모델이 마크다운을 출력하지 않도록 모든 본문 프롬프트에 공통으로 넣는 규칙
NO_MARKDOWN_RULE = (
    "- 마크다운 문법을 절대 쓰지 않는다. 미디어위키 문법만 쓴다: "
    "굵게는 '''텍스트''', 제목은 == 제목 ==, 목록은 * 항목. "
    "**굵게**, ## 제목, - 목록, [텍스트](URL) 같은 마크다운 기호는 쓰지 마라.\n"
)

# 입력 언어와 무관하게 출력을 자연스러운 한국어로 통일하는 규칙
KOREAN_OUTPUT_RULE = (
    "- 입력 자료(텍스트·지시·사진 속 글)가 영어·일본어·중국어 등 어떤 언어이든, "
    "생성하는 모든 문장·필드 값·제목·요약은 자연스러운 한국어 백과사전 문체로 쓴다.\n"
    "- 외국어 문장을 그대로 복사·번역투로 옮기지 말고, 한국어 위키에서 읽기 편한 문장으로 다시 쓴다.\n"
    "- 고유명사·제품명·모델명·약어(RTX, USB 등)는 한국어 위키 관례에 맞게 원문 표기를 유지해도 된다.\n"
    "- 수치·단위는 한국어 독자가 이해하기 쉬운 형태로 정리한다(예: 24GB, 3.5mm).\n"
)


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


def _extract_first_json_object(text: str) -> str | None:
    """문자열에서 첫 번째 균형 잡힌 {...} JSON 객체를 추출한다.

    약한 모델이 JSON 앞뒤에 설명 문장을 붙여도 본체만 골라낼 수 있게 한다.
    """
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def _parse_json_response(raw: str | None) -> dict:
    """AI 응답 문자열에서 JSON 객체를 파싱한다.

    1) 그대로 파싱 → 2) 코드블록 펜스 제거 후 파싱 → 3) 첫 {...} 블록 추출 파싱.
    모두 실패하면 JSONDecodeError를 던져 호출부의 repair 경로로 넘긴다.
    """
    if raw is None or not isinstance(raw, str) or not raw.strip():
        raise ValueError("AI 응답이 비어 있습니다.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    clean = raw.strip()
    if clean.startswith("```json"):
        clean = clean[7:]
    elif clean.startswith("```"):
        clean = clean[3:]
    if clean.endswith("```"):
        clean = clean[:-3]
    clean = clean.strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        candidate = _extract_first_json_object(clean)
        if candidate is None:
            raise
        return json.loads(candidate)


def _extract_openrouter_content(response: requests.Response) -> str:
    """OpenRouter 성공 응답에서 assistant content 문자열을 추출한다."""
    try:
        payload = response.json()
    except ValueError as exc:
        raise ValueError(f"OpenRouter 응답 JSON 파싱 실패: {exc}") from exc

    if payload.get("error"):
        raise ValueError(f"OpenRouter 오류: {payload['error']}")

    choices = payload.get("choices") or []
    if not choices:
        raise ValueError("OpenRouter 응답에 choices가 없습니다.")

    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()

    # reasoning 모델 등에서 content가 비고 reasoning만 있는 경우
    reasoning = message.get("reasoning")
    if isinstance(reasoning, str) and reasoning.strip():
        return reasoning.strip()

    snippet = (response.text or "")[:300].replace("\n", " ")
    raise ValueError(f"OpenRouter 응답 content가 비어 있습니다. — {snippet}")


def _build_system_prompt(template_name: str, templatedata: dict | None = None, has_images: bool = False) -> str:
    """틀 필드 추출용 OpenRouter 시스템 프롬프트를 생성한다.

    30B급 모델도 따라오기 쉽도록 역할/규칙/출력형식/필드안내를 짧은 블록으로 나눈다.
    """
    schema_section = build_field_prompt_section(template_name, templatedata)
    image_note = (
        "- 사진은 내용 파악용 참고 자료다. 본문에 [[파일:...]] 같은 파일 링크를 넣지 않는다.\n"
        if has_images
        else ""
    )

    return (
        "너는 한국어 미디어위키 문서를 쓰는 도우미다. "
        f"주어진 자료(텍스트와 사진)를 분석해 '{template_name}' 틀에 넣을 필드 값과 문서 본문을 만든다.\n"
        "\n"
        "[규칙]\n"
        f"{KOREAN_OUTPUT_RULE}"
        "- 자료에서 확인되는 사실만 쓴다. 확실하지 않은 값은 빈 문자열로 둔다.\n"
        "- 사용자 텍스트를 그대로 복사하지 말고 백과사전체 문장으로 다시 쓴다.\n"
        "- 대표 이미지는 시스템이 따로 넣으므로 사진·image 관련 필드는 비워 둔다.\n"
        f"{image_note}"
        "- body_wikitext에는 틀 호출({{...}})을 넣지 않는다. 틀은 시스템이 본문 위에 붙인다.\n"
        "- body_wikitext는 fields에 이미 넣은 수치·스펙을 그대로 반복하지 않는다. "
        "틀 필드로 담을 수 없는 배경 설명·특징 요약만 간단히 작성하고, 채울 내용이 없으면 빈 문자열로 둔다.\n"
        "- body_wikitext는 '== 제목 ==' 형식의 문단으로 나눠 쓴다.\n"
        f"{NO_MARKDOWN_RULE}"
        "\n"
        "[출력 형식]\n"
        "아래 키를 가진 순수 JSON만 출력한다. 코드블록(```)이나 설명 문장을 덧붙이지 않는다.\n"
        "{\n"
        '  "title": "문서 제목",\n'
        '  "fields": {"필드이름": "값"},\n'
        '  "body_wikitext": "== 개요 ==\\n내용...\\n\\n== 특징 ==\\n내용..."\n'
        "}\n"
        "\n"
        f"[필드 안내]\n{schema_section}"
    )


def _openrouter_http_error(response: requests.Response) -> requests.HTTPError:
    """OpenRouter 오류 응답을 HTTPError로 변환한다."""
    body_snippet = (response.text or "")[:500].replace("\n", " ")
    retry_after = response.headers.get("Retry-After") or response.headers.get("X-RateLimit-Reset")
    detail = f"HTTP {response.status_code} from OpenRouter"
    if retry_after:
        detail += f" (Retry-After={retry_after})"
    detail += f" — {body_snippet}" if body_snippet else ""
    return requests.HTTPError(detail, response=response)


def _is_openrouter_rate_limit(response: requests.Response) -> bool:
    """OpenRouter/Google upstream 429 rate limit 여부를 판별한다."""
    if response.status_code != 429:
        return False
    body = (response.text or "").lower()
    return "rate-limit" in body or "rate limited" in body or response.status_code == 429


def _record_openrouter_response(
    model: str,
    response: requests.Response,
    progress: TaskProgress | None,
) -> None:
    """OpenRouter HTTP 응답을 통계·운영자 로그에 기록한다."""
    ctx = getattr(progress, "context", {}) if progress else {}
    task_id = getattr(progress, "task_id", None) if progress else None
    queue_id = ctx.get("queue_id")
    if not queue_id and task_id:
        queue_id = get_queue_id_for_task(task_id)

    response_json = None
    try:
        response_json = response.json()
    except ValueError:
        pass

    record_openrouter_call(
        model,
        ok=response.ok,
        rate_limited=_is_openrouter_rate_limit(response),
        username=ctx.get("username"),
        task_id=task_id,
        queue_id=queue_id,
        job_type=ctx.get("job_type"),
        response_json=response_json,
    )


def _resolve_models(llm_profile: str) -> tuple[str, str, bool]:
    """(primary, fallback, fallback_on_any_error) 튜플을 반환한다."""
    if llm_profile == "bot":
        return (
            settings.BOT_AI_MODEL.strip(),
            settings.BOT_AI_MODEL_FALLBACK.strip(),
            True,
        )
    return (
        settings.AI_MODEL.strip(),
        settings.AI_MODEL_FALLBACK.strip(),
        False,
    )


def _call_openrouter(
    messages: list,
    progress: TaskProgress | None = None,
    *,
    llm_profile: str = "default",
) -> str:
    """OpenRouter Chat Completions API를 호출해 응답 텍스트를 받는다.

    기본 모델 429 시 한 번 더 재시도한 뒤, 여전히 429이면 fallback 모델로 전환한다.
    llm_profile='bot'이면 primary 실패(HTTP 오류 전반) 시 즉시 fallback을 시도한다.
    """
    headers = {
        "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
        "HTTP-Referer": "https://github.com/wiki-ai-extension",
        "X-Title": "Wiki AI Extension Bot",
        "Content-Type": "application/json",
    }
    primary, fallback, fallback_on_any_error = _resolve_models(llm_profile)

    def post(model: str) -> requests.Response:
        payload = {
            "model": model,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        return requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=120,
        )

    primary_rate_limited = False
    while True:
        response = post(primary)
        _record_openrouter_response(primary, response, progress)
        if response.ok:
            return _extract_openrouter_content(response)
        if _is_openrouter_rate_limit(response):
            if not primary_rate_limited:
                primary_rate_limited = True
                time.sleep(2)
                continue
            if not fallback or fallback == primary:
                raise _openrouter_http_error(response)
            if progress is not None:
                progress.log(MODEL_SWITCH_USER_MESSAGE, level="info", step="model_switch")
            break
        if fallback_on_any_error and fallback and fallback != primary:
            if progress is not None:
                progress.log(MODEL_SWITCH_USER_MESSAGE, level="info", step="model_switch")
            break
        raise _openrouter_http_error(response)

    response = post(fallback)
    _record_openrouter_response(fallback, response, progress)
    if response.ok:
        return _extract_openrouter_content(response)
    raise _openrouter_http_error(response)


def _build_image_content(images: list[dict] | None) -> list[dict]:
    """이미지 목록을 OpenRouter content image_url 항목으로 변환한다."""
    parts: list[dict] = []
    for image in images or []:
        mime = image.get("mime", "image/jpeg")
        b64 = image["base64"]
        parts.append(
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
        )
    return parts


def _request_json(
    messages: list,
    *,
    repair_hint: str,
    required_keys: tuple[str, ...] = (),
    progress: TaskProgress | None = None,
    llm_profile: str = "default",
) -> dict:
    """OpenRouter 호출 → JSON 파싱 → 실패 시 1회 repair 후 재파싱하는 공통 경로.

    파싱에 실패하거나 required_keys가 빠졌을 때만 추가로 한 번 더 호출한다
    (약한 모델 대비 + rate limit 절약).
    """
    raw = _call_openrouter(messages, progress=progress, llm_profile=llm_profile)
    try:
        data = _parse_json_response(raw)
        if all(k in data for k in required_keys):
            return data
    except json.JSONDecodeError:
        pass

    repair_messages = messages + [
        {"role": "assistant", "content": raw},
        {"role": "user", "content": repair_hint},
    ]
    return _parse_json_response(
        _call_openrouter(repair_messages, progress=progress, llm_profile=llm_profile)
    )


def extract_template_fields(
    text: str,
    template_name: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
    templatedata: dict | None = None,
    progress: TaskProgress | None = None,
    llm_profile: str = "default",
) -> dict:
    """OpenRouter로 틀 필드와 본문 위키텍스트 JSON을 생성한다."""
    settings.validate_openrouter_key()

    user_parts: list[str] = []
    if text.strip():
        user_parts.append(f"[원본 텍스트]\n{text.strip()}")
    if instruction:
        user_parts.append(f"[추가 지시]\n{instruction.strip()}")
    if not user_parts and images:
        user_parts.append("[안내] 별도 텍스트가 없으니 첨부된 사진만으로 작성한다.")
    user_text = "\n\n".join(user_parts) or "[안내] 자료가 부족하면 확인되는 항목만 채운다."

    content_array: list[dict] = [{"type": "text", "text": user_text}]
    content_array.extend(_build_image_content(images))

    messages = [
        {"role": "system", "content": _build_system_prompt(template_name, templatedata, has_images=bool(images))},
        {"role": "user", "content": content_array},
    ]

    return _request_json(
        messages,
        repair_hint="이전 응답이 유효한 JSON이 아니다. title, fields, body_wikitext 키를 가진 순수 JSON만 다시 출력하라.",
        progress=progress,
        llm_profile=llm_profile,
    )


def _build_append_system_prompt(
    template_name: str | None = None,
    templatedata: dict | None = None,
    has_images: bool = False,
    instruction_only: bool = False,
) -> str:
    """기존 문서 전체 편집용 시스템 프롬프트를 생성한다."""
    image_note = (
        "- 사진은 정보 파악용 참고 자료다. 사진 속 표·스펙·수치를 읽어 활용한다. "
        "본문에 [[파일:...]] 링크는 넣지 않는다(이미지는 시스템이 처리).\n"
        if has_images
        else "- 본문에 [[파일:...]] 링크는 넣지 않는다(이미지는 시스템이 처리).\n"
    )
    instruction_only_note = (
        "- 별도 자료 없이 지시사항과 기존 문서만으로 작업한다. "
        "지시에 맞게 본문·인포박스·섹션을 직접 고칠 수 있다.\n"
        if instruction_only
        else ""
    )

    template_block = ""
    if template_name and templatedata:
        schema = build_field_prompt_section(template_name, templatedata)
        template_block = (
            "\n[인포박스]\n"
            f"문서 상단의 '{template_name}' 틀 호출을 포함한 전체 wikitext를 출력한다.\n"
            "- 지시·자료에 따라 기존 필드 값도 수정·삭제·추가할 수 있다.\n"
            "- 근거 없는 추측은 넣지 않는다.\n"
            f"{schema}\n"
        )

    return (
        "너는 한국어 미디어위키 문서를 편집하는 도우미다.\n"
        "\n"
        "[가장 중요]\n"
        "- 입력으로 받은 기존 wikitext 전체를 바탕으로, 지시사항·추가 내용에 맞게 문서를 수정한다.\n"
        "- 본문 섹션 수정·삭제·재작성, 인포박스 필드 변경, 새 섹션 추가 모두 허용된다.\n"
        "- 지시 범위 밖의 내용은 불필요하게 지우지 않는다.\n"
        "\n"
        "[규칙]\n"
        f"{KOREAN_OUTPUT_RULE}"
        "- 백과사전체로 쓰고 '== 제목 ==' 형식의 문단으로 구성한다.\n"
        "- 틀 호출({{...}})은 문서 맨 위에 유지하거나 지시에 따라 갱신한다.\n"
        f"{instruction_only_note}"
        f"{image_note}"
        f"{NO_MARKDOWN_RULE}"
        f"{template_block}"
        "\n[출력 형식]\n"
        "아래 키를 가진 순수 JSON만 출력한다. 코드블록(```)이나 설명 문장을 붙이지 않는다.\n"
        "{\n"
        '  "wikitext": "수정된 문서 전체 wikitext...",\n'
        '  "summary": "변경 요약"\n'
        "}"
    )


def append_to_existing_page(
    existing_wikitext: str,
    text: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
    template_name: str | None = None,
    templatedata: dict | None = None,
    progress: TaskProgress | None = None,
) -> dict:
    """OpenRouter로 기존 문서 전체를 수정한 wikitext를 생성한다."""
    settings.validate_openrouter_key()
    instruction_only = bool(instruction and instruction.strip()) and not text.strip() and not images

    user_parts = [f"[기존 문서 wikitext]\n{existing_wikitext}"]
    if text.strip():
        user_parts.append(f"[추가·반영할 내용]\n{text.strip()}")
    if instruction:
        user_parts.append(f"[편집 지시]\n{instruction.strip()}")
    if instruction_only:
        user_parts.append("[안내] 별도 텍스트·이미지 없이 지시사항과 기존 문서만 참고해 편집한다.")
    elif not text.strip() and images:
        user_parts.append("[안내] 별도 텍스트가 없으니 첨부된 사진을 분석해 편집한다.")
    user_text = "\n\n".join(user_parts)

    content_array: list[dict] = [{"type": "text", "text": user_text}]
    content_array.extend(_build_image_content(images))

    messages = [
        {
            "role": "system",
            "content": _build_append_system_prompt(
                template_name,
                templatedata,
                has_images=bool(images),
                instruction_only=instruction_only,
            ),
        },
        {"role": "user", "content": content_array},
    ]

    data = _request_json(
        messages,
        repair_hint="이전 응답이 유효한 JSON이 아니다. wikitext, summary 키를 가진 순수 JSON만 다시 출력하라.",
        required_keys=("wikitext",),
        progress=progress,
    )
    if "wikitext" not in data:
        raise ValueError("AI 응답에 wikitext가 없습니다.")
    return data


def _build_dc_wiki_prompt(
    template_name: str | None = None,
    templatedata: dict | None = None,
    subject_title: str | None = None,
) -> str:
    """디시 글→위키 변환용 시스템 프롬프트를 생성한다.

    30B급 모델도 따라오기 쉽게 블록 구조로 나눈다. 사진은 분석 전용이며,
    본문이 짧으면 억지로 늘리지 않고 stub로 둔다.

    subject_title이 주어지면(사용자가 위키 제목을 강제) 커뮤니티 글을 요약하지 않고
    그 주제 자체를 설명하는 일반 백과사전 문서를 작성하도록 지시한다.
    """
    subject = (subject_title or "").strip()
    if subject:
        base = (
            "너는 디시인사이드 갤러리 글과 사진을 '자료'로 삼아 한국어 미디어위키 문서를 쓰는 편집자다.\n"
            f"작성할 문서의 주제는 '{subject}'이다.\n"
            "\n"
            "[가장 중요]\n"
            "- 이 글은 커뮤니티 게시글이다. 게시글을 요약하지 마라.\n"
            "- 글 제목(예: '가격 떴네')·글쓴이 감상·잡담·반응은 문서에 쓰지 않는다.\n"
            f"- '{subject}' 자체를 설명하는 일반적인 백과사전 문서를 작성한다.\n"
            "\n"
            "[자료 읽는 법]\n"
            f"- 글과 사진에서 '{subject}'에 해당하는 사실(제품 사양·수치·구성)만 골라낸다.\n"
            "- 사진 속 표·스크린샷의 스펙(칩셋·메모리·클럭·크기·단자·전력 등)을 읽어 본문에 글로 옮긴다.\n"
            "- 확인되지 않는 값은 지어내지 않는다.\n"
            "\n"
            "[작성 규칙]\n"
            "- 구어체·갤러리 은어·욕설·디시콘은 제거하고 백과사전체로 쓴다.\n"
            "- 사진은 참고만 하고 본문에 [[파일:...]] 링크는 넣지 않는다.\n"
            "- 사양이 많으면 '== 사양 ==' 섹션과 표(wikitable)·bullet로 정리한다.\n"
            "- 확인된 정보가 적으면 억지로 늘리지 말고 짧게 쓴다.\n"
            "- 문서 맨 아래 '== 출처 ==' 섹션에 원문 URL·갤러리명·작성자·작성일을 적는다.\n"
            f"{NO_MARKDOWN_RULE}"
        )
        title_field = f'"title": "{subject}"'
    else:
        base = (
            "너는 디시인사이드 갤러리 글을 한국어 미디어위키 문서로 바꾸는 편집자다.\n"
            "\n"
            "[자료 읽는 법]\n"
            "- 글 제목이 가장 중요한 단서다. 제목에서 핵심 주제(제품·사건·대상)를 먼저 파악한다.\n"
            "- 사진은 내용 파악용 자료다. 사진 속 제품명·가격·수치·스펙을 읽어 본문에 글로 풀어 쓴다.\n"
            "- 본문 텍스트가 짧으면 제목과 사진에서 얻은 사실로 보완하되, 없는 내용은 지어내지 않는다.\n"
            "\n"
            "[작성 규칙]\n"
            "- 구어체·갤러리 은어·욕설·디시콘은 제거하고 백과사전체로 다시 쓴다.\n"
            "- 사진은 참고만 하고 본문에 [[파일:...]] 링크는 넣지 않는다.\n"
            "- 내용이 풍부하면 '== 제목 ==' 섹션과 bullet, 표(wikitable)로 정리한다.\n"
            "- 내용이 한두 문장뿐이면 억지로 늘리지 말고 짧은 개요 한 단락으로 끝낸다.\n"
            "- 문서 맨 아래 '== 출처 ==' 섹션에 원문 URL·갤러리명·작성자·작성일을 적는다.\n"
            f"{NO_MARKDOWN_RULE}"
        )
        title_field = '"title": "문서 제목"'

    if template_name:
        schema_section = build_field_prompt_section(template_name, templatedata)
        base += (
            "\n[틀 필드]\n"
            f"'{template_name}' 틀에 넣을 값을 글과 사진에서 확인되는 것만 fields에 넣는다. 모르면 비운다.\n"
            f"{schema_section}\n"
            "\n[출력 형식]\n"
            "아래 키를 가진 순수 JSON만 출력한다. 코드블록이나 설명 문장을 붙이지 않는다.\n"
            "{" + title_field + ', "fields": {"필드이름": "값"}, "wikitext": "틀 호출 없이 본문만", "summary": "변경 요약"}'
        )
    else:
        base += (
            "\n[출력 형식]\n"
            "아래 키를 가진 순수 JSON만 출력한다. 코드블록이나 설명 문장을 붙이지 않는다.\n"
            "{" + title_field + ', "wikitext": "본문 위키텍스트", "summary": "변경 요약"}'
        )
    return base


def transform_dc_post_to_wiki(
    post,
    images: list[dict] | None = None,
    instruction: str | None = None,
    template_name: str | None = None,
    templatedata: dict | None = None,
    page_title: str | None = None,
    progress: TaskProgress | None = None,
) -> dict:
    """디시 글을 위키 문서 JSON으로 변환합니다.

    page_title(사용자가 강제한 위키 제목)이 주어지면 그 주제 자체를 설명하는
    일반 백과사전 문서를 작성한다. 커뮤니티 글의 제목·잡담은 자료로만 쓴다.
    """
    settings.validate_openrouter_key()

    subject = (page_title or "").strip()

    # 사진을 본문에 삽입하지 않으므로 [IMAGE:n] 위치 마커는 제거한다.
    body = re.sub(r"\[IMAGE:\d+\]", "", post.body_text)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()

    user_parts: list[str] = []
    if subject:
        user_parts.append(f"[문서 주제 — 이 제목의 대상을 설명할 것]\n{subject}")
        user_parts.append(f"[참고: 커뮤니티 글 제목 — 자료일 뿐, 문서에 쓰지 말 것]\n{post.title}")
    else:
        user_parts.append(f"[글 제목]\n{post.title}")
    user_parts.append(
        "[원문 정보]\n"
        f"갤러리: {post.gallery_name} ({post.gallery_id})\n"
        f"작성자: {post.author or '알 수 없음'}\n"
        f"작성일: {post.posted_at or '알 수 없음'}\n"
        f"원문 URL: {post.source_url}"
    )
    if body:
        user_parts.append(f"[본문]\n{body}")
    else:
        user_parts.append("[본문]\n(본문 텍스트가 거의 없음 — 제목과 사진으로 작성한다)")
    if post.attachments:
        user_parts.append("[첨부파일]\n" + ", ".join(post.attachments))
    if images:
        user_parts.append(f"[사진]\n{len(images)}장 제공됨 (내용 파악용, 본문에 파일 링크 넣지 않음)")
    if instruction:
        user_parts.append(f"[추가 지시]\n{instruction.strip()}")
    user_text = "\n\n".join(user_parts)

    content_array: list[dict] = [{"type": "text", "text": user_text}]
    content_array.extend(_build_image_content(images))

    messages = [
        {"role": "system", "content": _build_dc_wiki_prompt(template_name, templatedata, subject_title=subject or None)},
        {"role": "user", "content": content_array},
    ]

    repair_key_hint = "title, fields, wikitext, summary" if template_name else "title, wikitext, summary"
    data = _request_json(
        messages,
        repair_hint=f"이전 응답이 유효한 JSON이 아니다. {repair_key_hint} 키를 가진 순수 JSON만 다시 출력하라.",
        required_keys=("title", "wikitext"),
        progress=progress,
    )
    if "wikitext" not in data or "title" not in data:
        raise ValueError("AI 응답에 title 또는 wikitext가 없습니다.")
    return data
