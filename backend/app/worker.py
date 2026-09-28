"""Celery 워커 — 문서 생성·디시 import·문서 수정 작업을 실행한다.

세 작업 모두 "입력 로그 → 자료 수집 → AI 호출 → 위키 업로드 → 결과 반환" 순서로
진행된다. 각 단계는 이름 있는 헬퍼로 나눠 두었고, 세 작업이 공통으로 쓰는
예외 로깅·결과 조립은 task_support 모듈에 있다.
"""

import time

import requests
from celery import Celery
from celery.signals import task_failure, task_success

from app.ai.client import (
    append_to_existing_page,
    extract_template_fields,
    transform_dc_post_to_wiki,
)
from app.content.template_fields import filter_ai_fields
from app.content.wikitext import (
    build_gallery_section,
    generate_wikitext,
    list_templates,
    set_infobox_params,
    strip_markdown_artifacts,
)
from app.core.config import settings
from app.integrations.dcinside.errors import DcFetchError, DcParseError, InvalidDcUrlError
from app.integrations.dcinside.fetcher import fetch_post_html
from app.integrations.dcinside.images import download_images
from app.integrations.dcinside.parser import parse_dc_post
from app.integrations.dcinside.url_validator import parse_dc_url
from app.integrations.mediawiki import (
    PageConflictError,
    find_representative_image_param,
    get_page_wikitext,
    get_template_data,
    save_existing_page,
    upload_gallery_images,
    upload_to_mediawiki,
    upload_wikitext_page,
)
from app.storage.job_queue import get_queue_id_for_task, mark_completed, mark_failed
from app.storage.usage import get_models_for_task
from app.tasks.progress import TaskProgress
from app.tasks.support import (
    EDIT_PAGE_DRAFT_MESSAGE,
    NEW_PAGE_DRAFT_MESSAGE,
    UPLOAD_FAILURE_STEPS,
    describe_inputs,
    failure_logging,
    init_task_context,
    log_upload_outcome,
    upload_representative_or_warn,
    upload_summary,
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

# OpenRouter를 호출하는 세 태스크가 공유하는 데코레이터 옵션
OPENROUTER_TASK_OPTIONS = {
    "bind": True,
    "autoretry_for": (requests.RequestException,),
    "retry_kwargs": OPENROUTER_RETRY_KWARGS,
    "retry_backoff": False,
}

celery_app.conf.update(
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
    result_expires=settings.CELERY_RESULT_EXPIRES,
    task_autoretry_for=(requests.RequestException, ConnectionError, TimeoutError),
    retry_kwargs=OPENROUTER_RETRY_KWARGS,
    retry_backoff=False,
)

beat_schedule = {}
task_routes = {}

if settings.BOT_INGEST_ENABLED:
    beat_schedule.update(
        {
            "bot-ingest-tick": {
                "task": "bot.tick_ingest",
                "schedule": float(settings.BOT_BEAT_INTERVAL_SEC),
            },
        }
    )
    task_routes.update(
        {
            "bot.tick_ingest": {"queue": "bot_ingest"},
            "bot.parse_danawa_source": {"queue": "bot_ingest"},
            "bot.ingest_product_draft": {"queue": "bot_ingest"},
            "bot.ingest_part_draft": {"queue": "bot_ingest"},
        }
    )

if settings.AUTO_APPROVAL_ENABLED:
    beat_schedule["registration-tick"] = {
        "task": "registration.tick_check",
        "schedule": float(settings.AUTO_APPROVAL_INTERVAL_SEC),
    }
task_routes.update(
    {
        "registration.tick_check": {"queue": "registration"},
        "registration.verify_post": {"queue": "registration"},
    }
)
celery_app.conf.beat_schedule = beat_schedule
celery_app.conf.task_routes = task_routes

from app.bot.tasks import _register_tasks  # noqa: E402
from app.registration.tasks import _register_tasks as _register_registration_tasks  # noqa: E402

tick_bot_ingest, ingest_product_draft_task, parse_danawa_source_task = _register_tasks(celery_app)
ingest_part_draft_task = ingest_product_draft_task
tick_registration, verify_registration_post = _register_registration_tasks(celery_app)


# ─── Celery 시그널 — 큐 작업 상태 동기화 ────────────────────────────────────


@task_success.connect
def _on_task_success(sender=None, result=None, **kwargs):
    """Celery 작업 성공 시 연결된 큐 작업을 완료로 표시한다."""
    if task_id := getattr(getattr(sender, "request", None), "id", None):
        if queue_id := get_queue_id_for_task(task_id):
            mark_completed(
                queue_id,
                result if isinstance(result, dict) else None,
                models_used=get_models_for_task(task_id),
            )


@task_failure.connect
def _on_task_failure(task_id=None, exception=None, **kwargs):
    """Celery 작업 실패 시 연결된 큐 작업을 실패로 표시한다."""
    if task_id and exception is not None:
        if queue_id := get_queue_id_for_task(task_id):
            mark_failed(queue_id, f"{type(exception).__name__}: {exception}")


# ─── 새 문서 생성 ───────────────────────────────────────────────────────────


def _load_templatedata_verbose(progress: TaskProgress, template_name: str) -> dict | None:
    """TemplateData를 조회하고 파라미터 이름까지 진행 로그에 남긴다."""
    progress.log(
        f"미디어위키 TemplateData 조회 중 — Template:{template_name}",
        step="templatedata",
    )
    templatedata = get_template_data(template_name)
    if not (templatedata and templatedata.get("params")):
        progress.log("TemplateData 없음 — 일반 필드 추출 모드", level="warn", step="templatedata")
        return templatedata

    param_names = list(templatedata["params"].keys())
    progress.log(
        f"TemplateData 사용 — 파라미터 {len(param_names)}개: "
        f"{', '.join(param_names[:10])}" + ("..." if len(param_names) > 10 else ""),
        step="templatedata",
    )
    return templatedata


def _extract_fields_and_body(
    progress: TaskProgress,
    *,
    text: str,
    template_name: str,
    images: list[dict] | None,
    templatedata: dict | None,
) -> tuple[dict, str, str]:
    """AI로 틀 필드·본문을 만들고 (fields, 본문, AI가 제안한 제목) 을 반환한다.

    fields에서는 틀에 없는 키와 빈 값을 걸러낸다.
    """
    progress.log("OpenRouter API 호출 중 (틀 필드 + 본문 생성)...", step="ai_extract")
    extracted = extract_template_fields(
        text=text,
        template_name=template_name,
        images=images,
        templatedata=templatedata,
        progress=progress,
    )

    raw_fields = extracted.get("fields", {})
    fields = filter_ai_fields(raw_fields, templatedata)
    dropped = len(raw_fields) - len(fields)
    body_wikitext = (extracted.get("body_wikitext") or "").strip()

    progress.log(
        f"AI 추출 완료 — fields={len(fields)}개"
        + (f", 키: {', '.join(list(fields.keys())[:8])}" if fields else " (필드 없음)")
        + (f" (빈 값·틀 외 키 {dropped}개 정리)" if dropped > 0 else "")
        + f", 본문 {len(body_wikitext)}자",
        step="ai_extract",
    )
    return fields, body_wikitext, extracted.get("title") or ""


def _fill_representative_field(
    progress: TaskProgress,
    fields: dict,
    representative_image: dict,
    *,
    templatedata: dict | None,
    doc_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> None:
    """대표 이미지를 업로드해 틀의 사진 필드를 채운다. 실패해도 문서 생성은 계속한다."""
    image_param = find_representative_image_param(templatedata)
    progress.log(f"대표 이미지 업로드 중 — 틀 필드: {image_param}", step="wiki_upload")

    uploaded_name = upload_representative_or_warn(
        progress,
        representative_image,
        page_title=doc_title,
        task_id=task_id,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        skip_note="대표 이미지 없이 문서 생성을 계속합니다.",
    )
    if uploaded_name:
        fields[image_param] = uploaded_name
        progress.log(f"대표 이미지 설정 완료 — {image_param}={uploaded_name}", step="wiki_upload")


@celery_app.task(**OPENROUTER_TASK_OPTIONS)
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
    init_task_context(progress, "generate", wiki_username)

    with failure_logging(progress, retry_step="ai_extract", steps_by_error=UPLOAD_FAILURE_STEPS):
        progress.log(f"작업 시작 — 틀: {template_name}, 제목: {page_title}", step="start")
        progress.log(
            describe_inputs(text, images, representative_image, image_label="AI 이미지"),
            step="start",
        )

        templatedata = _load_templatedata_verbose(progress, template_name)
        fields, body_wikitext, ai_title = _extract_fields_and_body(
            progress,
            text=text,
            template_name=template_name,
            images=images,
            templatedata=templatedata,
        )

        doc_title = page_title.strip() or ai_title or f"AutoDoc_{int(time.time())}"
        if representative_image:
            _fill_representative_field(
                progress,
                fields,
                representative_image,
                templatedata=templatedata,
                doc_title=doc_title,
                task_id=self.request.id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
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
        log_upload_outcome(progress, upload_result, draft_message=NEW_PAGE_DRAFT_MESSAGE)

        return {
            **upload_summary(upload_result),
            "extracted_fields": fields,
            "body_wikitext": body_wikitext,
        }


# ─── 디시인사이드 import ────────────────────────────────────────────────────

DC_IMPORT_FAILURE_STEPS = {
    (InvalidDcUrlError, DcFetchError, DcParseError): "dc_parse",
    **UPLOAD_FAILURE_STEPS,
}


def _fetch_dc_post(progress: TaskProgress, url: str) -> tuple[object, list[dict], list[str]]:
    """디시 글을 받아 파싱하고 (post, AI에 넘길 이미지, 경고 목록) 을 반환한다."""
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
    for warning in warnings:
        progress.log(warning, level="warn", step="dc_images")
    progress.log(f"이미지 {len(images)}장 AI 전달 준비 완료", step="dc_images")

    return post, images, warnings


def _load_templatedata_brief(progress: TaskProgress, template_name: str | None) -> dict | None:
    """틀 이름이 있을 때만 TemplateData를 조회하고 파라미터 개수만 로그한다."""
    if not template_name:
        return None

    progress.log(f"TemplateData 조회 중 — {template_name}", step="templatedata")
    templatedata = get_template_data(template_name)
    if templatedata and templatedata.get("params"):
        progress.log(
            f"TemplateData 사용 — 파라미터 {len(templatedata['params'])}개",
            step="templatedata",
        )
    else:
        progress.log("TemplateData 없음 — 일반 필드 추출 모드", level="warn", step="templatedata")
    return templatedata


def _build_dc_wikitext(
    progress: TaskProgress,
    article: dict,
    template_name: str | None,
) -> str:
    """AI 변환 결과를 최종 wikitext로 만든다. 틀 필드가 있으면 틀 호출을 앞에 붙인다."""
    if template_name and article.get("fields"):
        progress.log(
            f"틀 '{template_name}' 적용 — fields {len(article['fields'])}개",
            step="ai_transform",
        )
        return generate_wikitext(template_name, article["fields"], article["wikitext"])
    return strip_markdown_artifacts(article["wikitext"])


def _dc_source_meta(post) -> dict:
    """결과에 담을 디시 원문 메타데이터를 만든다."""
    return {
        "gallery_id": post.gallery_id,
        "gallery_name": post.gallery_name,
        "author": post.author,
        "posted_at": post.posted_at,
        "image_count": len(post.images),
    }


@celery_app.task(**OPENROUTER_TASK_OPTIONS)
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
    init_task_context(progress, "dcimport", wiki_username)

    with failure_logging(
        progress,
        retry_step="ai_transform",
        steps_by_error=DC_IMPORT_FAILURE_STEPS,
    ):
        post, images, warnings = _fetch_dc_post(progress, url)
        templatedata = _load_templatedata_brief(progress, template_name)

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
        wikitext = _build_dc_wikitext(progress, article, template_name)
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
        log_upload_outcome(progress, upload_result, draft_message=NEW_PAGE_DRAFT_MESSAGE)

        return {
            **upload_summary(upload_result),
            "source_url": post.source_url,
            "source_meta": _dc_source_meta(post),
            "warnings": warnings,
        }


# ─── 기존 문서 수정 ─────────────────────────────────────────────────────────

APPEND_FAILURE_STEPS = {
    PageConflictError: "fetch_page",
    PermissionError: "wiki_upload",
}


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


def _load_page_for_edit(progress: TaskProgress, page_title: str) -> str:
    """편집할 기존 문서의 wikitext를 불러온다. 문서가 없으면 PageConflictError."""
    progress.log("기존 문서 내용 조회 중...", step="fetch_page")
    existing_wikitext = get_page_wikitext(page_title)
    if existing_wikitext is None:
        raise PageConflictError(f"페이지 '{page_title}'를 찾을 수 없습니다.")
    progress.log(f"기존 문서 {len(existing_wikitext)}자 로드 완료", step="fetch_page")
    return existing_wikitext


def _edit_page_with_ai(
    progress: TaskProgress,
    *,
    existing_wikitext: str,
    text: str,
    instruction: str | None,
    images: list[dict] | None,
    infobox_name: str | None,
    templatedata: dict | None,
) -> tuple[str, str]:
    """AI로 문서 전체 수정본을 만들어 (wikitext, 변경 요약) 을 반환한다."""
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

    summary = result.get("summary", "")
    progress.log(
        f"AI 생성 완료 — {len(merged_wikitext)}자, 요약: {summary}",
        step="ai_append",
    )
    return merged_wikitext, summary


def _overwrite_infobox_image(
    progress: TaskProgress,
    merged_wikitext: str,
    representative_image: dict,
    *,
    infobox_name: str,
    templatedata: dict,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> str:
    """대표 이미지를 업로드해 인포박스 사진 필드를 덮어쓴 wikitext를 반환한다."""
    image_param = find_representative_image_param(templatedata)
    if not image_param:
        return merged_wikitext

    progress.log(f"대표 이미지 업로드 중 — 틀 필드: {image_param}", step="wiki_upload")
    uploaded = upload_representative_or_warn(
        progress,
        representative_image,
        page_title=page_title,
        task_id=task_id,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        skip_note="대표 이미지 없이 계속합니다.",
    )
    if not uploaded:
        return merged_wikitext

    merged_wikitext, updated = set_infobox_params(
        merged_wikitext,
        infobox_name,
        {image_param: uploaded},
        overwrite=True,
    )
    if updated:
        progress.log(f"대표 이미지 설정 완료 — {image_param}={uploaded}", step="wiki_upload")
    return merged_wikitext


def _append_gallery_section(
    progress: TaskProgress,
    merged_wikitext: str,
    images: list[dict],
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> str:
    """추가 이미지를 위키에 올리고 갤러리 섹션을 본문 끝에 덧붙인다."""
    progress.log(f"추가 이미지 {len(images)}장 업로드 중...", step="wiki_upload")
    uploaded_names = upload_gallery_images(
        images,
        page_title=page_title,
        task_id=task_id,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
    )
    if uploaded_names:
        progress.log(f"갤러리 이미지 {len(uploaded_names)}장 추가", step="wiki_upload")

    gallery_section = build_gallery_section(uploaded_names)
    if not gallery_section:
        return merged_wikitext
    return merged_wikitext.rstrip() + "\n\n" + gallery_section + "\n"


@celery_app.task(**OPENROUTER_TASK_OPTIONS)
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
    init_task_context(progress, "append", wiki_username)

    with failure_logging(progress, retry_step="ai_append", steps_by_error=APPEND_FAILURE_STEPS):
        progress.log(f"작업 시작 — 대상 문서: {page_title}", step="start")
        progress.log(describe_inputs(text, images, representative_image, instruction), step="start")

        existing_wikitext = _load_page_for_edit(progress, page_title)

        infobox_name, infobox_params, templatedata = _detect_infobox(existing_wikitext)
        if infobox_name and templatedata:
            progress.log(
                f"인포박스 감지 — 틀:{infobox_name}, 필드 {len(infobox_params)}개",
                step="ai_append",
            )
        else:
            progress.log("인포박스 틀 없음 — 본문 편집만 진행", step="ai_append")

        merged_wikitext, summary = _edit_page_with_ai(
            progress,
            existing_wikitext=existing_wikitext,
            text=text,
            instruction=instruction,
            images=images,
            infobox_name=infobox_name,
            templatedata=templatedata,
        )

        if representative_image and infobox_name and templatedata:
            merged_wikitext = _overwrite_infobox_image(
                progress,
                merged_wikitext,
                representative_image,
                infobox_name=infobox_name,
                templatedata=templatedata,
                page_title=page_title,
                task_id=self.request.id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
            )

        if images:
            merged_wikitext = _append_gallery_section(
                progress,
                merged_wikitext,
                images,
                page_title=page_title,
                task_id=self.request.id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
            )

        if merged_wikitext == existing_wikitext:
            progress.log("변경된 내용이 없습니다.", level="warn", step="wiki_upload")

        progress.log("미디어위키 업로드 중...", step="wiki_upload")
        upload_result = save_existing_page(
            page_title=page_title,
            new_wikitext=merged_wikitext,
            task_id=self.request.id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )
        log_upload_outcome(progress, upload_result, draft_message=EDIT_PAGE_DRAFT_MESSAGE)

        return {**upload_summary(upload_result), "summary": summary}
