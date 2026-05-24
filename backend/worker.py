import time

import requests
from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded

from ai_client import extract_template_fields
from config import settings
from mediawiki_client import PageConflictError, upload_to_mediawiki

celery_app = Celery(
    "autodocs_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

celery_app.conf.update(
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
    result_expires=settings.CELERY_RESULT_EXPIRES,
    task_autoretry_for=(requests.RequestException, ConnectionError, TimeoutError),
    retry_kwargs={"max_retries": 3},
    retry_backoff=True,
    retry_backoff_max=60,
)


@celery_app.task(bind=True, autoretry_for=(requests.RequestException,), retry_kwargs={"max_retries": 3})
def generate_wiki_doc_task(
    self,
    text: str,
    template_name: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
):
    try:
        self.update_state(state="PROGRESS", meta={"message": "AI 분석 시작..."})
        print(f"[{self.request.id}] Processing AI... Template: {template_name}")

        extracted_data = extract_template_fields(
            text=text,
            template_name=template_name,
            instruction=instruction,
            images=images,
        )
        print(f"[{self.request.id}] AI Extraction Result: {extracted_data}")

        self.update_state(state="PROGRESS", meta={"message": "미디어위키 업로드 시작..."})

        doc_title = extracted_data.get("title", f"AutoDoc_{int(time.time())}")
        fields = extracted_data.get("fields", {})
        print(f"[{self.request.id}] Uploading to MediaWiki... Title: {doc_title}")

        upload_result = upload_to_mediawiki(
            doc_title=doc_title,
            template_name=template_name,
            fields=fields,
            task_id=self.request.id,
        )

        if upload_result.get("mock"):
            print(f"[{self.request.id}] [Mock Mode] MediaWiki upload skipped.")

        return {
            "status": "success",
            "page_title": upload_result["page_title"],
            "extracted_fields": fields,
            "wikitext": upload_result["wikitext"],
            "url": upload_result["url"],
            "mock": upload_result.get("mock", False),
        }

    except PageConflictError:
        raise
    except SoftTimeLimitExceeded as exc:
        print(f"[{self.request.id}] Task timed out")
        raise exc
    except Exception as exc:
        print(f"[{self.request.id}] Error: {exc}")
        raise
