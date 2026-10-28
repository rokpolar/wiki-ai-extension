"""Redis 키 이름 레지스트리.

앱이 쓰는 모든 Redis 키는 여기서만 만든다. 모든 키는 `ai_extension:` 네임스페이스
아래에 영역(session, job, draft, stats, log, ratelimit, registration)별로 나뉜다.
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


def stats_models(day: str) -> str:
    return _key("stats", "models", day)


def stats_task_models(task_id: str) -> str:
    return _key("stats", "task_models", task_id)


STATS_DATES = _key("stats", "dates")


# ─── 운영자 로그 ───────────────────────────────────────────────────────────


def admin_log(log_id: str) -> str:
    return _key("admin_log", log_id)


ADMIN_LOGS_INDEX = _key("admin_logs", "index")


# ─── 호출 횟수 제한 ────────────────────────────────────────────────────────


def rate_limit(bucket: str) -> str:
    return _key("ratelimit", bucket)


# ─── ChatGPT MCP plugin OAuth ───────────────────────────────────────────────


def plugin_oauth_client(client_id_hash: str) -> str:
    return _key("plugin", "oauth", "client", client_id_hash)


# 등록된 OAuth 클라이언트 목록 (sorted set, score = 만료 시각) — 전체 개수 상한 계산용
PLUGIN_OAUTH_CLIENT_INDEX = _key("plugin", "oauth", "clients")


def plugin_oauth_transaction(transaction_hash: str) -> str:
    return _key("plugin", "oauth", "transaction", transaction_hash)


def plugin_oauth_code(code_hash: str) -> str:
    return _key("plugin", "oauth", "code", code_hash)


def plugin_oauth_access(token_hash: str) -> str:
    return _key("plugin", "oauth", "access", token_hash)


def plugin_oauth_refresh(token_hash: str) -> str:
    return _key("plugin", "oauth", "refresh", token_hash)


def plugin_oauth_wiki_session(session_hash: str) -> str:
    return _key("plugin", "oauth", "wiki_session", session_hash)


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
