"""Celery application, queue routing and Beat schedule. Workers load registration approval
tasks from app.registration.tasks through include.
"""

from __future__ import annotations

from celery import Celery

from app.core.config import settings

QUEUE_DEFAULT = "celery"
QUEUE_REGISTRATION = "registration"

celery_app = Celery(
    "wiki_ai_extension",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.registration.tasks"],
)

celery_app.conf.update(
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
    result_expires=settings.CELERY_RESULT_EXPIRES,
    task_default_queue=QUEUE_DEFAULT,
    task_routes={
        "registration.*": {"queue": QUEUE_REGISTRATION},
    },
    # Long tasks and concurrency=1: do not prefetch work that another worker can process.
    worker_prefetch_multiplier=1,
)


def _beat_schedule() -> dict:
    schedule: dict = {}
    if settings.AUTO_APPROVAL_ENABLED:
        schedule["registration-tick"] = {
            "task": "registration.tick_check",
            "schedule": float(settings.AUTO_APPROVAL_INTERVAL_SEC),
        }
    return schedule


celery_app.conf.beat_schedule = _beat_schedule()
