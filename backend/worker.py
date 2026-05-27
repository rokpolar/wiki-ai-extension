import time

import requests
from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded

from ai_client import extract_template_fields, transform_dc_post_to_wiki
from config import settings
from dcinside.errors import DcFetchError, DcParseError, InvalidDcUrlError
from dcinside.fetcher import fetch_post_html
from dcinside.images import download_images
from dcinside.parser import parse_dc_post
from dcinside.url_validator import parse_dc_url
from mediawiki_client import (
    PageConflictError,
    get_template_data,
    upload_to_mediawiki,
    upload_wikitext_page,
)
from task_progress import TaskProgress

celery_app = Celery(
    "autodocs_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

OPENROUTER_RETRY_KWARGS = {
    "max_retries": 3,
    "countdown": settings.OPENROUTER_RETRY_DELAY_SEC,
}

celery_app.conf.update(
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
    result_expires=settings.CELERY_RESULT_EXPIRES,
    task_autoretry_for=(requests.RequestException, ConnectionError, TimeoutError),
    retry_kwargs=OPENROUTER_RETRY_KWARGS,
    retry_backoff=False,
)


def _compute_retry_countdown(task, exc: Exception) -> int:
    """Celery countdown과 Retry-After 헤더를 반영해 다음 재시도까지 대기(초)를 추정."""
    countdown = settings.OPENROUTER_RETRY_DELAY_SEC
    response = getattr(exc, "response", None)
    if response is not None:
        ra = response.headers.get("Retry-After")
        if ra:
            try:
                countdown = max(countdown, int(float(ra)))
            except ValueError:
                pass
    return countdown


def _handle_retryable_error(progress: TaskProgress, task, exc: Exception, step: str) -> None:
    progress.log_error(exc, step=step)
    if isinstance(exc, requests.RequestException):
        countdown = _compute_retry_countdown(task, exc)
        progress.log_retry(exc, step=step, countdown=countdown)
    raise


@celery_app.task(
    bind=True,
    autoretry_for=(requests.RequestException,),
    retry_kwargs=OPENROUTER_RETRY_KWARGS,
    retry_backoff=False,
)
def generate_wiki_doc_task(
    self,
    text: str,
    template_name: str,
    page_title: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
):
    progress = TaskProgress(self, task_label="generate")
    try:
        progress.log(
            f"작업 시작 — 틀: {template_name}, 제목: {page_title}",
            step="start",
        )
        progress.log(
            f"입력: 텍스트 {len(text)}자, 이미지 {len(images or [])}장",
            step="start",
        )

        progress.log(
            f"미디어위키 TemplateData 조회 중 — Template:{template_name}",
            step="templatedata",
        )
        templatedata = get_template_data(template_name)
        if templatedata and templatedata.get("params"):
            param_names = list(templatedata["params"].keys())
            progress.log(
                f"TemplateData 사용 — 파라미터 {len(param_names)}개: "
                f"{', '.join(param_names[:10])}"
                + ("..." if len(param_names) > 10 else ""),
                step="templatedata",
            )
        else:
            progress.log(
                "TemplateData 없음 — 로컬 schemas.json 사용",
                level="warn",
                step="templatedata",
            )

        progress.log("OpenRouter API 호출 중 (틀 필드 추출)...", step="ai_extract")
        extracted_data = extract_template_fields(
            text=text,
            template_name=template_name,
            instruction=instruction,
            images=images,
            templatedata=templatedata,
        )
        fields = extracted_data.get("fields", {})
        progress.log(
            f"AI 추출 완료 — fields={len(fields)}개"
            + (f", 키: {', '.join(list(fields.keys())[:8])}" if fields else " (필드 없음)"),
            step="ai_extract",
        )

        doc_title = page_title.strip() or extracted_data.get("title") or f"AutoDoc_{int(time.time())}"

        progress.log(f"미디어위키 업로드 중 — 제목: {doc_title}", step="wiki_upload")
        upload_result = upload_to_mediawiki(
            doc_title=doc_title,
            template_name=template_name,
            fields=fields,
            task_id=self.request.id,
        )

        if upload_result.get("mock"):
            progress.log("Mock 모드 — 실제 위키 업로드 생략", level="warn", step="wiki_upload")

        progress.log(f"완료 — {upload_result.get('url', '')}", step="done", level="success")

        return {
            "status": "success",
            "page_title": upload_result["page_title"],
            "extracted_fields": fields,
            "wikitext": upload_result["wikitext"],
            "url": upload_result["url"],
            "mock": upload_result.get("mock", False),
        }

    except PageConflictError as exc:
        progress.log_error(exc, step="wiki_upload")
        raise
    except requests.RequestException as exc:
        _handle_retryable_error(progress, self, exc, step="ai_extract")
    except SoftTimeLimitExceeded as exc:
        progress.log_error(exc, step="timeout")
        raise
    except Exception as exc:
        progress.log_error(exc, step="error")
        raise


@celery_app.task(
    bind=True,
    autoretry_for=(requests.RequestException,),
    retry_kwargs=OPENROUTER_RETRY_KWARGS,
    retry_backoff=False,
)
def import_dcinside_task(
    self,
    url: str,
    instruction: str | None = None,
    page_title: str | None = None,
):
    progress = TaskProgress(self, task_label="dcimport")
    try:
        progress.log(f"작업 시작 — URL: {url}", step="start")

        parts = parse_dc_url(url)
        progress.log(f"URL 검증 완료 — {parts.gallery_id} #{parts.post_no}", step="validate")

        progress.log("디시 글 HTML 다운로드 중...", step="dc_fetch")
        html = fetch_post_html(parts.canonical_url)

        progress.log("본문·이미지 파싱 중...", step="dc_parse")
        post = parse_dc_post(html, parts)
        progress.log(
            f"파싱 완료 — 제목={post.title!r}, 이미지 {len(post.images)}장, "
            f"첨부 {len(post.attachments)}개",
            step="dc_parse",
        )

        progress.log("이미지 다운로드 중...", step="dc_images")
        images, warnings = download_images(post.images)
        for w in warnings:
            progress.log(w, level="warn", step="dc_images")
        progress.log(f"이미지 {len(images)}장 AI 전달 준비 완료", step="dc_images")

        if settings.DC_REQUEST_DELAY_SEC:
            time.sleep(settings.DC_REQUEST_DELAY_SEC)

        progress.log("OpenRouter API 호출 중 (위키 변환)...", step="ai_transform")
        article = transform_dc_post_to_wiki(post, images=images, instruction=instruction)
        final_title = (page_title or article.get("title") or post.title).strip()
        wikitext = article["wikitext"]
        progress.log(f"AI 변환 완료 — 위키 제목: {final_title}", step="ai_transform")

        progress.log("미디어위키 업로드 중...", step="wiki_upload")
        upload_result = upload_wikitext_page(
            doc_title=final_title,
            wikitext=wikitext,
            task_id=self.request.id,
            source_url=post.source_url,
        )

        if upload_result.get("mock"):
            progress.log("Mock 모드 — 실제 위키 업로드 생략", level="warn", step="wiki_upload")

        progress.log(f"완료 — {upload_result.get('url', '')}", step="done", level="success")

        return {
            "status": "success",
            "page_title": upload_result["page_title"],
            "wikitext": upload_result["wikitext"],
            "url": upload_result["url"],
            "source_url": post.source_url,
            "source_meta": {
                "gallery_id": post.gallery_id,
                "gallery_name": post.gallery_name,
                "author": post.author,
                "posted_at": post.posted_at,
                "image_count": len(post.images),
            },
            "warnings": warnings,
            "mock": upload_result.get("mock", False),
        }

    except (InvalidDcUrlError, DcFetchError, DcParseError) as exc:
        progress.log_error(exc, step="dc_parse")
        raise
    except PageConflictError as exc:
        progress.log_error(exc, step="wiki_upload")
        raise
    except requests.RequestException as exc:
        _handle_retryable_error(progress, self, exc, step="ai_transform")
    except SoftTimeLimitExceeded as exc:
        progress.log_error(exc, step="timeout")
        raise
    except Exception as exc:
        progress.log_error(exc, step="error")
        raise
