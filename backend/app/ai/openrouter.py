"""OpenRouter Chat Completions 호출 계층 — HTTP 전송, 모델 전환, JSON 응답 파싱.

이 모듈은 "무엇을 물어볼지"(프롬프트)는 모르고, "어떻게 물어보고 어떻게 받아낼지"만 안다.
프롬프트는 ai_prompts, 작업별 조립은 ai_client가 담당한다.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

import requests

from app.core.config import settings
from app.storage.jobs import get_queue_id_for_task
from app.storage.usage import record_openrouter_call

if TYPE_CHECKING:
    from app.tasks.progress import TaskProgress

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
REQUEST_TIMEOUT_SEC = 120
# 첫 429 응답 후 같은 모델로 재시도하기 전 잠시 대기하는 시간
RATE_LIMIT_RETRY_SLEEP_SEC = 2

MODEL_SWITCH_USER_MESSAGE = "모델을 변경합니다"


# ─── JSON 응답 파싱 ─────────────────────────────────────────────────────────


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


def _strip_code_fence(text: str) -> str:
    """```json ... ``` 형태의 코드블록 펜스를 벗겨낸다."""
    clean = text.strip()
    if clean.startswith("```json"):
        clean = clean[7:]
    elif clean.startswith("```"):
        clean = clean[3:]
    if clean.endswith("```"):
        clean = clean[:-3]
    return clean.strip()


def parse_json_response(raw: str | None) -> dict:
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

    clean = _strip_code_fence(raw)
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        candidate = _extract_first_json_object(clean)
        if candidate is None:
            raise
        return json.loads(candidate)


def extract_openrouter_content(response: requests.Response) -> str:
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


# ─── 오류·사용량 기록 ───────────────────────────────────────────────────────


def openrouter_http_error(response: requests.Response) -> requests.HTTPError:
    """OpenRouter 오류 응답을 HTTPError로 변환한다."""
    body_snippet = (response.text or "")[:500].replace("\n", " ")
    retry_after = response.headers.get("Retry-After") or response.headers.get("X-RateLimit-Reset")
    detail = f"HTTP {response.status_code} from OpenRouter"
    if retry_after:
        detail += f" (Retry-After={retry_after})"
    detail += f" — {body_snippet}" if body_snippet else ""
    return requests.HTTPError(detail, response=response)


def is_openrouter_rate_limit(response: requests.Response) -> bool:
    """OpenRouter/Google upstream 429 rate limit 여부를 판별한다."""
    return response.status_code == 429


def _record_openrouter_response(
    model: str,
    response: requests.Response,
    progress: TaskProgress | None,
) -> None:
    """OpenRouter HTTP 응답을 통계·운영자 로그에 기록한다."""
    ctx = getattr(progress, "context", {}) if progress else {}
    task_id = getattr(progress, "task_id", None) if progress else None
    queue_id = ctx.get("queue_id") or (get_queue_id_for_task(task_id) if task_id else None)

    try:
        response_json = response.json()
    except ValueError:
        response_json = None

    record_openrouter_call(
        model,
        ok=response.ok,
        rate_limited=is_openrouter_rate_limit(response),
        username=ctx.get("username"),
        task_id=task_id,
        queue_id=queue_id,
        job_type=ctx.get("job_type"),
        response_json=response_json,
    )


# ─── 모델 선택·호출 ─────────────────────────────────────────────────────────


def resolve_models(llm_profile: str) -> tuple[str, str, bool]:
    """(primary, fallback, fallback_on_any_error) 튜플을 반환한다.

    'bot' 프로필은 수집 봇용 모델을 쓰고, primary가 어떤 오류로 실패해도 바로 fallback한다.
    """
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


def _post_chat_completion(model: str, messages: list) -> requests.Response:
    """OpenRouter Chat Completions 엔드포인트에 한 번 요청한다."""
    headers = {
        "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
        "HTTP-Referer": "https://github.com/wiki-ai-extension",
        "X-Title": "Wiki AI Extension Bot",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    return requests.post(
        OPENROUTER_URL,
        headers=headers,
        json=payload,
        timeout=REQUEST_TIMEOUT_SEC,
    )


def _log_model_switch(progress: TaskProgress | None) -> None:
    """사용자에게 모델 전환 사실을 알린다."""
    if progress is not None:
        progress.log(MODEL_SWITCH_USER_MESSAGE, level="info", step="model_switch")


def _try_model(
    model: str,
    messages: list,
    progress: TaskProgress | None,
) -> tuple[requests.Response, str | None]:
    """모델 한 번 호출 — (응답, 성공 시 content) 를 반환한다."""
    response = _post_chat_completion(model, messages)
    _record_openrouter_response(model, response, progress)
    return response, extract_openrouter_content(response) if response.ok else None


def call_openrouter(
    messages: list,
    progress: TaskProgress | None = None,
    *,
    llm_profile: str = "default",
) -> str:
    """OpenRouter를 호출해 응답 텍스트를 받는다.

    기본 모델이 429면 잠깐 기다렸다 같은 모델로 한 번 더 시도하고, 그래도 429면
    fallback 모델로 전환한다. llm_profile='bot'이면 429가 아닌 오류에도 바로 전환한다.
    fallback이 없거나 primary와 같으면 전환하지 않고 오류를 그대로 올린다.
    """
    primary, fallback, fallback_on_any_error = resolve_models(llm_profile)
    can_fallback = bool(fallback) and fallback != primary

    for attempt in (1, 2):
        response, content = _try_model(primary, messages, progress)
        if content is not None:
            return content

        rate_limited = is_openrouter_rate_limit(response)
        if rate_limited and attempt == 1:
            time.sleep(RATE_LIMIT_RETRY_SLEEP_SEC)
            continue
        if not (can_fallback and (rate_limited or fallback_on_any_error)):
            raise openrouter_http_error(response)
        break

    _log_model_switch(progress)
    response, content = _try_model(fallback, messages, progress)
    if content is not None:
        return content
    raise openrouter_http_error(response)


# ─── 메시지 조립·JSON 요청 ──────────────────────────────────────────────────


def build_image_content(images: list[dict] | None) -> list[dict]:
    """이미지 목록을 OpenRouter content의 image_url 항목으로 변환한다."""
    return [
        {
            "type": "image_url",
            "image_url": {
                "url": f"data:{image.get('mime', 'image/jpeg')};base64,{image['base64']}"
            },
        }
        for image in images or []
    ]


def build_messages(system_prompt: str, user_text: str, images: list[dict] | None = None) -> list:
    """시스템 프롬프트 + (텍스트 + 이미지) 사용자 메시지 쌍을 만든다."""
    return [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [{"type": "text", "text": user_text}, *build_image_content(images)],
        },
    ]


def request_json(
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
    raw = call_openrouter(messages, progress=progress, llm_profile=llm_profile)
    try:
        data = parse_json_response(raw)
        if all(key in data for key in required_keys):
            return data
    except json.JSONDecodeError:
        pass

    repair_messages = messages + [
        {"role": "assistant", "content": raw},
        {"role": "user", "content": repair_hint},
    ]
    return parse_json_response(
        call_openrouter(repair_messages, progress=progress, llm_profile=llm_profile)
    )
