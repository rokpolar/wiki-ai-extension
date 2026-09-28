"""Celery 시그널 — 문서 작업의 성공·실패를 작업(job) 기록에 반영한다."""

from __future__ import annotations

from celery.signals import task_failure, task_success

from app.storage.jobs import get_queue_id_for_task, mark_completed, mark_failed
from app.storage.usage import get_models_for_task


@task_success.connect
def _on_task_success(sender=None, result=None, **_kwargs) -> None:
    task_id = getattr(getattr(sender, "request", None), "id", None)
    if task_id and (queue_id := get_queue_id_for_task(task_id)):
        mark_completed(
            queue_id,
            result if isinstance(result, dict) else None,
            models_used=get_models_for_task(task_id),
        )


@task_failure.connect
def _on_task_failure(task_id=None, exception=None, **_kwargs) -> None:
    if task_id and exception is not None and (queue_id := get_queue_id_for_task(task_id)):
        mark_failed(queue_id, f"{type(exception).__name__}: {exception}")
