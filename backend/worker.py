import time

import requests
from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import task_failure, task_success

from ai_client import append_to_existing_page, extract_template_fields, transform_dc_post_to_wiki
from config import settings
from dcinside.errors import DcFetchError, DcParseError, InvalidDcUrlError
from dcinside.fetcher import fetch_post_html
from dcinside.images import download_images
from dcinside.parser import parse_dc_post
from dcinside.url_validator import parse_dc_url
from job_queue import get_queue_id_for_task, mark_completed, mark_failed
from usage_tracker import get_models_for_task
from mediawiki_client import (
    PageConflictError,
    find_representative_image_param,
    get_page_wikitext,
    get_template_data,
    save_existing_page,
    upload_gallery_images,
    upload_representative_image,
    upload_to_mediawiki,
    upload_wikitext_page,
)
from task_progress import TaskProgress
from template_loader import filter_ai_fields
from wikitext import (
    build_gallery_section,
    generate_wikitext,
    list_templates,
    set_infobox_params,
    strip_markdown_artifacts,
)

celery_app = Celery(
    "ai_extension_worker",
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

if settings.BOT_INGEST_ENABLED:
    celery_app.conf.beat_schedule = {
        "bot-ingest-tick": {
            "task": "bot.tick_ingest",
            "schedule": float(settings.BOT_BEAT_INTERVAL_SEC),
        },
    }
    celery_app.conf.task_routes = {
        "bot.tick_ingest": {"queue": "bot_ingest"},
        "bot.parse_danawa_source": {"queue": "bot_ingest"},
        "bot.ingest_product_draft": {"queue": "bot_ingest"},
        "bot.ingest_part_draft": {"queue": "bot_ingest"},
    }

from bot.tasks import _register_tasks  # noqa: E402

tick_bot_ingest, ingest_product_draft_task, parse_danawa_source_task = _register_tasks(celery_app)
ingest_part_draft_task = ingest_product_draft_task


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
    """재시도 가능한 HTTP 오류를 로그하고 예외를 다시 발생시킨다."""
    progress.log_error(exc, step=step)
    if isinstance(exc, requests.RequestException):
        countdown = _compute_retry_countdown(task, exc)
        progress.log_retry(exc, step=step, countdown=countdown)
    raise


def _init_progress(progress: TaskProgress, job_type: str, wiki_username: str | None) -> None:
    """운영자 로그·통계용 작업 컨텍스트를 설정한다."""
    queue_id = get_queue_id_for_task(progress.task_id)
    progress.set_context(username=wiki_username, queue_id=queue_id, job_type=job_type)


@task_success.connect
def _on_task_success(sender=None, result=None, **kwargs):
    """Celery 작업 성공 시 연결된 큐 작업을 완료로 표시한다."""
    if task_id := getattr(getattr(sender, "request", None), "id", None):
        if queue_id := get_queue_id_for_task(task_id):
            models_used = get_models_for_task(task_id)
            mark_completed(
                queue_id,
                result if isinstance(result, dict) else None,
                models_used=models_used,
            )


@task_failure.connect
def _on_task_failure(task_id=None, exception=None, **kwargs):
    """Celery 작업 실패 시 연결된 큐 작업을 실패로 표시한다."""
    if task_id and exception is not None:
        if queue_id := get_queue_id_for_task(task_id):
            mark_failed(queue_id, f"{type(exception).__name__}: {exception}")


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
    images: list[dict] | None = None,
    representative_image: dict | None = None,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
    instruction: str | None = None,
    source_url: str | None = None,
):
    """AI로 틀 필드·본문을 생성해 새 위키 문서를 업로드한다."""
    progress = TaskProgress(self, task_label="generate")
    _init_progress(progress, "generate", wiki_username)
    try:
        progress.log(
            f"작업 시작 — 틀: {template_name}, 제목: {page_title}",
            step="start",
        )
        progress.log(
            f"입력: 텍스트 {len(text)}자, AI 이미지 {len(images or [])}장"
            + (", 대표 이미지 1장" if representative_image else ""),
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
                "TemplateData 없음 — 일반 필드 추출 모드",
                level="warn",
                step="templatedata",
            )

        progress.log("OpenRouter API 호출 중 (틀 필드 + 본문 생성)...", step="ai_extract")
        extracted_data = extract_template_fields(
            text=text,
            template_name=template_name,
            images=images,
            templatedata=templatedata,
            progress=progress,
        )
        raw_fields = extracted_data.get("fields", {})
        fields = filter_ai_fields(raw_fields, templatedata)
        dropped = len(raw_fields) - len(fields)
        body_wikitext = (extracted_data.get("body_wikitext") or "").strip()
        progress.log(
            f"AI 추출 완료 — fields={len(fields)}개"
            + (f", 키: {', '.join(list(fields.keys())[:8])}" if fields else " (필드 없음)")
            + (f" (빈 값·틀 외 키 {dropped}개 정리)" if dropped > 0 else "")
            + f", 본문 {len(body_wikitext)}자",
            step="ai_extract",
        )

        doc_title = page_title.strip() or extracted_data.get("title") or f"AutoDoc_{int(time.time())}"

        if representative_image:
            image_param = find_representative_image_param(templatedata)
            progress.log(f"대표 이미지 업로드 중 — 틀 필드: {image_param}", step="wiki_upload")
            try:
                uploaded_name = upload_representative_image(
                    representative_image,
                    page_title=doc_title,
                    task_id=self.request.id,
                    wiki_cookies=wiki_cookies,
                    wiki_username=wiki_username,
                )
                if uploaded_name:
                    fields[image_param] = uploaded_name
                    progress.log(
                        f"대표 이미지 설정 완료 — {image_param}={uploaded_name}",
                        step="wiki_upload",
                    )
            except PermissionError as exc:
                progress.log(
                    f"{exc} — 대표 이미지 없이 문서 생성을 계속합니다.",
                    level="warn",
                    step="wiki_upload",
                )

        progress.log(f"미디어위키 업로드 중 — 제목: {doc_title}", step="wiki_upload")
        upload_result = upload_to_mediawiki(
            doc_title=doc_title,
            template_name=template_name,
            fields=fields,
            body_wikitext=body_wikitext,
            task_id=self.request.id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )

        if upload_result.get("mock"):
            progress.log("Mock 모드 — 실제 위키 업로드 생략", level="warn", step="wiki_upload")
        elif upload_result.get("draft"):
            progress.log(
                "초안 생성 완료 — 위키 저장은 허용된 사용자가 로그인 후 직접 수행해야 합니다",
                level="warn",
                step="wiki_upload",
            )

        progress.log(f"완료 — {upload_result.get('url', '')}", step="done", level="success")

        return {
            "status": "success",
            "page_title": upload_result["page_title"],
            "extracted_fields": fields,
            "body_wikitext": body_wikitext,
            "wikitext": upload_result["wikitext"],
            "url": upload_result["url"],
            "mock": upload_result.get("mock", False),
            "draft": upload_result.get("draft", False),
            "saved": upload_result.get("saved", False),
            "message": upload_result.get("message"),
        }

    except PageConflictError as exc:
        progress.log_error(exc, step="wiki_upload")
        raise
    except PermissionError as exc:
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
    template_name: str | None = None,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
):
    """디시 글을 가져와 AI 변환 후 위키 문서로 업로드한다."""
    progress = TaskProgress(self, task_label="dcimport")
    _init_progress(progress, "dcimport", wiki_username)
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

        templatedata = None
        if template_name:
            progress.log(f"TemplateData 조회 중 — {template_name}", step="templatedata")
            templatedata = get_template_data(template_name)
            if templatedata and templatedata.get("params"):
                progress.log(f"TemplateData 사용 — 파라미터 {len(templatedata['params'])}개", step="templatedata")
            else:
                progress.log("TemplateData 없음 — 일반 필드 추출 모드", level="warn", step="templatedata")

        if settings.DC_REQUEST_DELAY_SEC:
            time.sleep(settings.DC_REQUEST_DELAY_SEC)

        progress.log("OpenRouter API 호출 중 (위키 변환)...", step="ai_transform")
        article = transform_dc_post_to_wiki(
            post,
            images=images,
            instruction=instruction,
            template_name=template_name,
            templatedata=templatedata,
            page_title=page_title,
            progress=progress,
        )
        final_title = (page_title or article.get("title") or post.title).strip()

        if template_name and article.get("fields"):
            body_wikitext = article["wikitext"]
            wikitext = generate_wikitext(template_name, article["fields"], body_wikitext)
            progress.log(f"틀 '{template_name}' 적용 — fields {len(article['fields'])}개", step="ai_transform")
        else:
            wikitext = strip_markdown_artifacts(article["wikitext"])
        progress.log(f"AI 변환 완료 — 위키 제목: {final_title}", step="ai_transform")

        progress.log("미디어위키 업로드 중...", step="wiki_upload")
        upload_result = upload_wikitext_page(
            doc_title=final_title,
            wikitext=wikitext,
            task_id=self.request.id,
            source_url=post.source_url,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )

        if upload_result.get("mock"):
            progress.log("Mock 모드 — 실제 위키 업로드 생략", level="warn", step="wiki_upload")
        elif upload_result.get("draft"):
            progress.log(
                "초안 생성 완료 — 위키 저장은 허용된 사용자가 로그인 후 직접 수행해야 합니다",
                level="warn",
                step="wiki_upload",
            )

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
            "draft": upload_result.get("draft", False),
            "saved": upload_result.get("saved", False),
            "message": upload_result.get("message"),
        }

    except (InvalidDcUrlError, DcFetchError, DcParseError) as exc:
        progress.log_error(exc, step="dc_parse")
        raise
    except PageConflictError as exc:
        progress.log_error(exc, step="wiki_upload")
        raise
    except PermissionError as exc:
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


def _detect_infobox(existing_wikitext: str) -> tuple[str | None, dict, dict | None]:
    """기존 wikitext에서 TemplateData를 가진 첫 인포박스 틀을 찾는다.

    (틀 이름, 현재 파라미터{이름: 값}, TemplateData) 튜플을 반환한다.
    못 찾으면 (None, {}, None).
    """
    for tpl in list_templates(existing_wikitext)[:10]:
        td = get_template_data(tpl["name"])
        if td and td.get("params"):
            return tpl["name"], tpl["params"], td
    return None, {}, None


@celery_app.task(
    bind=True,
    autoretry_for=(requests.RequestException,),
    retry_kwargs=OPENROUTER_RETRY_KWARGS,
    retry_backoff=False,
)
def append_to_page_task(
    self,
    page_title: str,
    text: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
    representative_image: dict | None = None,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
):
    """기존 위키 페이지를 AI로 편집한다.

    본문·인포박스·섹션을 지시에 따라 수정하고, 대표사진·갤러리 이미지를 반영한다.
    """
    progress = TaskProgress(self, task_label="append")
    _init_progress(progress, "append", wiki_username)
    try:
        progress.log(f"작업 시작 — 대상 문서: {page_title}", step="start")
        progress.log(
            f"입력: 텍스트 {len(text)}자, 이미지 {len(images or [])}장"
            + (", 대표 이미지 1장" if representative_image else "")
            + (f", 지시사항 {len((instruction or '').strip())}자" if (instruction or "").strip() else ""),
            step="start",
        )

        progress.log("기존 문서 내용 조회 중...", step="fetch_page")
        existing_wikitext = get_page_wikitext(page_title)
        if existing_wikitext is None:
            raise PageConflictError(f"페이지 '{page_title}'를 찾을 수 없습니다.")
        progress.log(f"기존 문서 {len(existing_wikitext)}자 로드 완료", step="fetch_page")

        infobox_name, infobox_params, templatedata = _detect_infobox(existing_wikitext)
        if infobox_name and templatedata:
            progress.log(
                f"인포박스 감지 — 틀:{infobox_name}, 필드 {len(infobox_params)}개",
                step="ai_append",
            )
        else:
            progress.log("인포박스 틀 없음 — 본문 편집만 진행", step="ai_append")

        progress.log("OpenRouter API 호출 중 (문서 편집 생성)...", step="ai_append")
        result = append_to_existing_page(
            existing_wikitext=existing_wikitext,
            text=text,
            instruction=instruction,
            images=images,
            template_name=infobox_name,
            templatedata=templatedata,
            progress=progress,
        )
        merged_wikitext = strip_markdown_artifacts(result.get("wikitext", "")).strip()
        if not merged_wikitext:
            raise ValueError("AI가 수정된 wikitext를 반환하지 않았습니다.")
        progress.log(
            f"AI 생성 완료 — {len(merged_wikitext)}자, 요약: {result.get('summary', '')}",
            step="ai_append",
        )

        # 대표 이미지: 업로드 시 인포박스 사진 필드를 덮어쓴다
        if representative_image and infobox_name and templatedata:
            image_param = find_representative_image_param(templatedata)
            if image_param:
                progress.log(f"대표 이미지 업로드 중 — 틀 필드: {image_param}", step="wiki_upload")
                try:
                    uploaded = upload_representative_image(
                        representative_image,
                        page_title=page_title,
                        task_id=self.request.id,
                        wiki_cookies=wiki_cookies,
                        wiki_username=wiki_username,
                    )
                    if uploaded:
                        merged_wikitext, updated = set_infobox_params(
                            merged_wikitext,
                            infobox_name,
                            {image_param: uploaded},
                            overwrite=True,
                        )
                        if updated:
                            progress.log(
                                f"대표 이미지 설정 완료 — {image_param}={uploaded}",
                                step="wiki_upload",
                            )
                except PermissionError as exc:
                    progress.log(
                        f"{exc} — 대표 이미지 없이 계속합니다.",
                        level="warn",
                        step="wiki_upload",
                    )

        # 추가 이미지: 위키에 업로드 후 갤러리 섹션으로 덧붙인다
        gallery_section = ""
        if images:
            progress.log(f"추가 이미지 {len(images)}장 업로드 중...", step="wiki_upload")
            uploaded_names = upload_gallery_images(
                images,
                page_title=page_title,
                task_id=self.request.id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
            )
            gallery_section = build_gallery_section(uploaded_names)
            if uploaded_names:
                progress.log(f"갤러리 이미지 {len(uploaded_names)}장 추가", step="wiki_upload")

        if gallery_section:
            merged_wikitext = merged_wikitext.rstrip() + "\n\n" + gallery_section + "\n"

        if merged_wikitext == existing_wikitext:
            progress.log(
                "변경된 내용이 없습니다.",
                level="warn",
                step="wiki_upload",
            )

        progress.log("미디어위키 업로드 중...", step="wiki_upload")
        upload_result = save_existing_page(
            page_title=page_title,
            new_wikitext=merged_wikitext,
            task_id=self.request.id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )

        if upload_result.get("mock"):
            progress.log("Mock 모드 — 실제 위키 업로드 생략", level="warn", step="wiki_upload")
        elif upload_result.get("draft"):
            progress.log(
                "초안 생성 완료 — 위키 편집 화면에서 검토 후 저장하세요",
                level="warn",
                step="wiki_upload",
            )

        progress.log(f"완료 — {upload_result.get('url', '')}", step="done", level="success")

        return {
            "status": "success",
            "page_title": upload_result["page_title"],
            "summary": result.get("summary", ""),
            "wikitext": upload_result["wikitext"],
            "url": upload_result["url"],
            "mock": upload_result.get("mock", False),
            "draft": upload_result.get("draft", False),
            "saved": upload_result.get("saved", False),
            "message": upload_result.get("message"),
        }

    except PageConflictError as exc:
        progress.log_error(exc, step="fetch_page")
        raise
    except PermissionError as exc:
        progress.log_error(exc, step="wiki_upload")
        raise
    except requests.RequestException as exc:
        _handle_retryable_error(progress, self, exc, step="ai_append")
    except SoftTimeLimitExceeded as exc:
        progress.log_error(exc, step="timeout")
        raise
    except Exception as exc:
        progress.log_error(exc, step="error")
        raise
