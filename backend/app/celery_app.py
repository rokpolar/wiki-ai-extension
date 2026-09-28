"""Celery 앱 정의 — 큐 라우팅과 Beat 스케줄.

태스크 본문은 app.tasks.documents(문서 작업), app.bot.tasks(부품 수집 봇),
app.registration.tasks(가입 자동 승인)에 있고, `include`로 워커가 불러온다.
"""

from __future__ import annotations

from celery import Celery

from app.core.config import settings

QUEUE_DEFAULT = "celery"
QUEUE_BOT = "bot_ingest"
QUEUE_REGISTRATION = "registration"

celery_app = Celery(
    "wiki_ai_extension",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.documents", "app.bot.tasks", "app.registration.tasks"],
)

celery_app.conf.update(
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
    result_expires=settings.CELERY_RESULT_EXPIRES,
    task_default_queue=QUEUE_DEFAULT,
    task_routes={
        "bot.*": {"queue": QUEUE_BOT},
        "registration.*": {"queue": QUEUE_REGISTRATION},
    },
    # 작업이 길고 워커 concurrency가 1이라 미리 가져오지 않는다 (다른 워커가 대신 처리할 수 있게)
    worker_prefetch_multiplier=1,
)


def _beat_schedule() -> dict:
    schedule: dict = {}
    if settings.BOT_INGEST_ENABLED:
        schedule["bot-ingest-tick"] = {
            "task": "bot.tick_ingest",
            "schedule": float(settings.BOT_BEAT_INTERVAL_SEC),
        }
    if settings.AUTO_APPROVAL_ENABLED:
        schedule["registration-tick"] = {
            "task": "registration.tick_check",
            "schedule": float(settings.AUTO_APPROVAL_INTERVAL_SEC),
        }
    return schedule


celery_app.conf.beat_schedule = _beat_schedule()
