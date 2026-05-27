import json
from datetime import datetime, timezone

import redis

from config import settings

LOG_KEY_PREFIX = "autodocs:logs:"
MAX_LOG_ENTRIES = 50


def _redis_client():
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def append_task_log(task_id: str, message: str, level: str = "info", step: str = "") -> None:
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
    """Celery 작업 진행 로그 + update_state 메타."""

    def __init__(self, task, task_label: str = ""):
        self.task = task
        self.task_label = task_label
        self.step = "init"
        self._max_retries = task.max_retries if task.max_retries is not None else 3

    @property
    def task_id(self) -> str:
        return self.task.request.id

    @property
    def retry_count(self) -> int:
        return self.task.request.retries

    @property
    def max_retries(self) -> int:
        return self._max_retries

    def log(self, message: str, level: str = "info", step: str | None = None) -> None:
        if step:
            self.step = step
        full = f"[{self.task_label}] {message}" if self.task_label else message
        append_task_log(self.task_id, full, level=level, step=self.step)
        print(f"[{self.task_id}] {full}")
        self._update_state(message, level=level)

    def log_error(self, exc: BaseException, step: str | None = None) -> None:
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
