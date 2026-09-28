"""Redis 키 이름 레지스트리.

앱이 쓰는 모든 Redis 키는 여기서만 만든다. 모든 키는 `ai_extension:` 네임스페이스
아래에 영역(session, job, draft, stats, log, bot, registration)별로 나뉜다.
Celery 자체 키(celery-task-meta-*, _kombu.*)는 Celery가 관리한다.
"""

from __future__ import annotations

NAMESPACE = "ai_extension"


def _key(*parts: object) -> str:
    return ":".join((NAMESPACE, *(str(part) for part in parts)))


# ─── 인증 세션 ─────────────────────────────────────────────────────────────


def session(sid: str) -> str:
    return _key("session", sid)


def user_groups_cache(username: str) -> str:
    return _key("session", "groups", username)


# ─── 위키 메타데이터 캐시 ──────────────────────────────────────────────────


def templatedata(template_name: str) -> str:
    return _key("cache", "templatedata", template_name)


TEMPLATE_LIST_CACHE = _key("cache", "template_list")


# ─── 문서 작업(job) 기록 ───────────────────────────────────────────────────


def job(queue_id: str) -> str:
    return _key("job", queue_id)


def job_by_task(task_id: str) -> str:
    return _key("job_by_task", task_id)


def jobs_by_user(username: str) -> str:
    return _key("jobs", "user", username)


JOBS_ALL = _key("jobs", "all")
JOBS_FAILED = _key("jobs", "failed")


def task_logs(task_id: str) -> str:
    return _key("task_logs", task_id)


# ─── 사용자 임시저장 ───────────────────────────────────────────────────────


def draft(draft_id: str) -> str:
    return _key("draft", draft_id)


def drafts_by_user(username: str) -> str:
    return _key("drafts", "user", username)


# ─── 사용량 통계 ───────────────────────────────────────────────────────────


def stats_calls(day: str) -> str:
    return _key("stats", "calls", day)


def stats_bot_calls(day: str) -> str:
    return _key("stats", "bot_calls", day)


def stats_bot_skips(day: str) -> str:
    return _key("stats", "bot_skips", day)


def stats_models(day: str) -> str:
    return _key("stats", "models", day)


def stats_task_models(task_id: str) -> str:
    return _key("stats", "task_models", task_id)


STATS_DATES = _key("stats", "dates")


# ─── 운영자 로그 ───────────────────────────────────────────────────────────


def admin_log(log_id: str) -> str:
    return _key("admin_log", log_id)


ADMIN_LOGS_INDEX = _key("admin_logs", "index")


# ─── 부품 수집 봇 ──────────────────────────────────────────────────────────

BOT_BULK_MODE = _key("bot", "bulk_mode")
BOT_CIRCUIT_FETCH = _key("bot", "circuit", "fetch")
BOT_CIRCUIT_LLM = _key("bot", "circuit", "llm")
BOT_FAILURES_FETCH = _key("bot", "failures", "fetch")
BOT_FAILURES_LLM = _key("bot", "failures", "llm")
BOT_DRAFTED_TITLES = _key("bot", "drafted_titles")
BOT_MANIFEST_VERSION = _key("bot", "manifest_version")


def bot_source(source_id: str) -> str:
    return _key("bot", "source", source_id)


BOT_SOURCES_ALL = _key("bot", "sources", "all")
BOT_SOURCES_PENDING = _key("bot", "sources", "pending")
BOT_SOURCES_DLQ = _key("bot", "sources", "dlq")


def bot_product(product_id: str) -> str:
    return _key("bot", "product", product_id)


BOT_PRODUCTS_ALL = _key("bot", "products", "all")
BOT_PRODUCTS_PENDING = _key("bot", "products", "pending")
BOT_PRODUCTS_DLQ = _key("bot", "products", "dlq")


def bot_draft(draft_id: str) -> str:
    return _key("bot", "draft", draft_id)


def bot_drafts_by_status(status: str) -> str:
    return _key("bot", "drafts", "status", status)


BOT_DRAFTS_INDEX = _key("bot", "drafts", "index")


# ─── 신규 가입 자동 승인 ───────────────────────────────────────────────────

REGISTRATION_TICK_LOCK = _key("registration", "tick_lock")
REGISTRATION_DC_GATE_LOCK = _key("registration", "dc", "gate_lock")
REGISTRATION_DC_NEXT_AT = _key("registration", "dc", "next_at")


def registration_gallog_cache(uid: str, gallery_name: str, threshold: int) -> str:
    return _key("registration", "gallog", uid, gallery_name.casefold(), threshold)


def registration_parse_failures(parser_name: str) -> str:
    return _key("registration", "parse_failures", parser_name)


def registration_parse_incident(parser_name: str) -> str:
    return _key("registration", "parse_incident", parser_name)
