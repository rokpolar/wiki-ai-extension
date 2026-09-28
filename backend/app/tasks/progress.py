import json
from datetime import UTC, datetime

import redis

from app.core.config import settings
from app.storage.admin_logs import append_admin_log

LOG_KEY_PREFIX = "ai_extension:logs:"
MAX_LOG_ENTRIES = 50


def _redis_client():
    """작업 로그용 Redis 클라이언트를 반환한다."""
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _now_iso() -> str:
    """UTC ISO 형식 현재 시각 문자열을 반환한다."""
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def append_task_log(task_id: str, message: str, level: str = "info", step: str = "") -> None:
    """Redis에 작업 로그 항목을 추가한다."""
    entry = {
        "ts": _now_iso(),
        "level": level,
        "message": message,
        "step": step,
    }
    key = f"{LOG_KEY_PREFIX}{task_id}"
    client = _redis_client()
    client.lpush(key, json.dumps(entry, ensure_ascii=False))
    client.ltrim(key, 0, MAX_LOG_ENTRIES - 1)
    client.expire(key, settings.CELERY_RESULT_EXPIRES)


def get_task_logs(task_id: str) -> list[dict]:
    """작업 ID에 저장된 로그 목록을 시간순으로 반환한다."""
    key = f"{LOG_KEY_PREFIX}{task_id}"
    client = _redis_client()
    raw_entries = client.lrange(key, 0, MAX_LOG_ENTRIES - 1)
    logs = []
    for raw in reversed(raw_entries):
        try:
            logs.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return logs


class TaskProgress:
    """Celery 작업 진행 로그와 PROGRESS 상태 갱신을 담당한다."""

    def __init__(self, task, task_label: str = ""):
        """Celery task와 라벨로 진행 추적 객체를 초기화한다."""
        self.task = task
        self.task_label = task_label
        self.step = "init"
        self._max_retries = task.max_retries if task.max_retries is not None else 3
        self._context: dict = {}

    @property
    def context(self) -> dict:
        """작업 컨텍스트(username, queue_id, job_type)를 반환한다."""
        return dict(self._context)

    def set_context(
        self,
        *,
        username: str | None = None,
        queue_id: str | None = None,
        job_type: str | None = None,
    ) -> None:
        """운영자 로그·통계에 포함할 작업 컨텍스트를 설정한다."""
        if username is not None:
            self._context["username"] = username
        if queue_id is not None:
            self._context["queue_id"] = queue_id
        if job_type is not None:
            self._context["job_type"] = job_type

    @property
    def task_id(self) -> str:
        """바인딩된 Celery 작업 ID를 반환한다."""
        return self.task.request.id

    @property
    def retry_count(self) -> int:
        """현재까지의 Celery 재시도 횟수를 반환한다."""
        return self.task.request.retries

    @property
    def max_retries(self) -> int:
        """설정된 최대 재시도 횟수를 반환한다."""
        return self._max_retries

    def log(self, message: str, level: str = "info", step: str | None = None) -> None:
        """진행 메시지를 로그·stdout·Celery 상태에 기록한다."""
        if step:
            self.step = step
        full = f"[{self.task_label}] {message}" if self.task_label else message
        append_task_log(self.task_id, full, level=level, step=self.step)
        append_admin_log(
            full,
            level=level,
            step=self.step,
            username=self._context.get("username"),
            task_id=self.task_id,
            queue_id=self._context.get("queue_id"),
            job_type=self._context.get("job_type"),
            source="task",
        )
        print(f"[{self.task_id}] {full}")
        self._update_state(message, level=level)

    def log_error(self, exc: BaseException, step: str | None = None) -> None:
        """예외를 오류 수준으로 진행 로그에 남긴다."""
        if step:
            self.step = step
        msg = f"{type(exc).__name__}: {exc}"
        self.log(msg, level="error", step=self.step)

    def log_retry(
        self,
        exc: BaseException,
        step: str | None = None,
        countdown: int | None = None,
    ) -> None:
        """재시도 예정임을 경고 수준으로 로그에 남긴다."""
        if step:
            self.step = step
        attempt = self.retry_count + 1
        wait_str = f", 약 {countdown}초 후 재시작" if countdown is not None else ""
        msg = (
            f"재시도 예정 ({attempt}/{self.max_retries}{wait_str}) — "
            f"{type(exc).__name__}: {exc}"
        )
        self.log(msg, level="warn", step=self.step)

    def _update_state(self, message: str, level: str = "info") -> None:
        """최근 로그를 포함해 Celery 작업 상태를 PROGRESS로 갱신한다."""
        logs = get_task_logs(self.task_id)
        self.task.update_state(
            state="PROGRESS",
            meta={
                "step": self.step,
                "message": message,
                "level": level,
                "logs": logs[-20:],
                "retry_count": self.retry_count,
                "max_retries": self.max_retries,
            },
        )
