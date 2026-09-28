"""Celery 작업 진행 상황 기록 — 작업 로그·운영자 로그·PROGRESS 상태를 한 번에 갱신한다."""

from __future__ import annotations

import logging

from app.storage.admin_logs import append_admin_log
from app.storage.task_logs import append_task_log, get_task_logs

logger = logging.getLogger(__name__)

# PROGRESS 상태 meta에 실어 보내는 최근 로그 수
PROGRESS_LOG_TAIL = 20


class TaskProgress:
    """Celery bound task 하나의 진행 로그를 남긴다."""

    def __init__(self, task, task_label: str = ""):
        self.task = task
        self.task_label = task_label
        self.step = "init"
        self._max_retries = task.max_retries if task.max_retries is not None else 0
        self._context: dict = {}

    @property
    def context(self) -> dict:
        """운영자 로그·통계에 쓰는 작업 컨텍스트(username, queue_id, job_type)."""
        return dict(self._context)

    def set_context(
        self,
        *,
        username: str | None = None,
        queue_id: str | None = None,
        job_type: str | None = None,
    ) -> None:
        for name, value in (("username", username), ("queue_id", queue_id), ("job_type", job_type)):
            if value is not None:
                self._context[name] = value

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
        """진행 메시지를 작업 로그·운영자 로그·Celery 상태에 기록한다."""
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
        logger.info("[%s] %s", self.task_id, full)
        self.task.update_state(
            state="PROGRESS",
            meta={
                "step": self.step,
                "message": message,
                "level": level,
                "logs": get_task_logs(self.task_id)[-PROGRESS_LOG_TAIL:],
                "retry_count": self.retry_count,
                "max_retries": self.max_retries,
            },
        )

    def log_error(self, exc: BaseException, step: str | None = None) -> None:
        self.log(f"{type(exc).__name__}: {exc}", level="error", step=step)

    def log_retry(
        self,
        exc: BaseException,
        step: str | None = None,
        countdown: int | None = None,
    ) -> None:
        wait = f", 약 {countdown}초 후 재시작" if countdown is not None else ""
        self.log(
            f"재시도 예정 ({self.retry_count + 1}/{self.max_retries}{wait}) — "
            f"{type(exc).__name__}: {exc}",
            level="warn",
            step=step,
        )
