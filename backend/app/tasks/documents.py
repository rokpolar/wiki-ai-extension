"""사용자 문서 작업 — 새 문서 생성, 디시 글 가져오기, 기존 문서 AI 편집.

세 작업 모두 "입력 로그 → 자료 수집 → AI 호출 → 위키 업로드 → 결과 반환" 순서로 진행된다.
예외 로깅·결과 조립은 app.tasks.support에 있다.
"""

from __future__ import annotations

import time

from app.ai.client import (
    append_to_existing_page,
    extract_template_fields,
    transform_dc_post_to_wiki,
)
from app.celery_app import celery_app
from app.content.template_fields import filter_ai_fields
from app.content.wikitext import (
    build_gallery_section,
    generate_wikitext,
    list_templates,
    set_infobox_params,
    strip_markdown_artifacts,
)
from app.core.config import settings
from app.integrations.dcinside import (
    DcClient,
    DcError,
    DcPostData,
    parse_dc_post,
    parse_dc_url,
)
from app.integrations.dcinside.images import download_images
from app.integrations.mediawiki import (
    PageConflictError,
    WikiPermissionError,
    find_representative_image_param,
    get_page_wikitext,
    get_template_data,
    get_templates_data,
    publish_new_page,
    publish_page_edit,
    upload_gallery_images,
)
from app.tasks import signals  # noqa: F401  작업 성공·실패를 작업 기록에 반영하는 시그널 등록
from app.tasks.progress import TaskProgress
from app.tasks.support import (
    EDIT_PAGE_DRAFT_MESSAGE,
    NEW_PAGE_DRAFT_MESSAGE,
    RETRYABLE_ERRORS,
    UPLOAD_FAILURE_STEPS,
    describe_inputs,
    failure_logging,
    init_task_context,
    log_upload_outcome,
    upload_representative_or_warn,
    upload_summary,
)

JOB_GENERATE = "generate"
JOB_APPEND = "append"
JOB_DCIMPORT = "dcimport"

# OpenRouter를 호출하는 세 작업이 공유하는 옵션 — 일시적 오류는 고정 간격으로 재시도한다
DOCUMENT_TASK_OPTIONS = {
    "bind": True,
    "autoretry_for": RETRYABLE_ERRORS,
    "retry_kwargs": {
        "max_retries": settings.OPENROUTER_MAX_RETRIES,
        "countdown": settings.OPENROUTER_RETRY_DELAY_SEC,
    },
    "retry_backoff": False,
}

# 인포박스를 찾을 때 확인하는 틀 호출 수
_INFOBOX_SCAN_LIMIT = 10


def _log_templatedata(progress: TaskProgress, template_name: str, *, verbose: bool) -> dict | None:
    """TemplateData를 조회해 사용 여부(verbose면 파라미터 이름까지)를 로그로 남긴다."""
    progress.log(f"미디어위키 TemplateData 조회 중 — Template:{template_name}", step="templatedata")
    templatedata = get_template_data(template_name)
    params = list((templatedata or {}).get("params") or {})
    if not params:
        progress.log("TemplateData 없음 — 일반 필드 추출 모드", level="warn", step="templatedata")
        return templatedata
    detail = f": {', '.join(params[:10])}{'...' if len(params) > 10 else ''}" if verbose else ""
    progress.log(f"TemplateData 사용 — 파라미터 {len(params)}개{detail}", step="templatedata")
    return templatedata


# ─── 새 문서 생성 ───────────────────────────────────────────────────────────


def _extract_fields_and_body(
    progress: TaskProgress,
    *,
    text: str,
    template_name: str,
    images: list[dict] | None,
    templatedata: dict | None,
) -> tuple[dict, str, str]:
    """AI로 (틀 필드, 본문, AI 제안 제목)을 만든다. 틀에 없는 키·빈 값은 걸러낸다."""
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

    keys_note = f", 키: {', '.join(list(fields)[:8])}" if fields else " (필드 없음)"
    dropped_note = f" (빈 값·틀 외 키 {dropped}개 정리)" if dropped > 0 else ""
    progress.log(
        f"AI 추출 완료 — fields={len(fields)}개{keys_note}{dropped_note}, 본문 {len(body_wikitext)}자",
        step="ai_extract",
    )
    return fields, body_wikitext, extracted.get("title") or ""


def _upload_representative_for_template(
    progress: TaskProgress,
    image: dict,
    templatedata: dict | None,
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
    skip_note: str,
) -> tuple[str, str] | None:
    """대표 이미지 필드를 결정해 업로드하고 (필드, 파일명)을 반환한다."""
    image_param = find_representative_image_param(templatedata)
    progress.log(f"대표 이미지 업로드 중 — 틀 필드: {image_param}", step="wiki_upload")
    uploaded = upload_representative_or_warn(
        progress,
        image,
        page_title=page_title,
        task_id=task_id,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        skip_note=skip_note,
    )
    return (image_param, uploaded) if uploaded else None


@celery_app.task(name="documents.generate", **DOCUMENT_TASK_OPTIONS)
def generate_wiki_doc_task(
    self,
    text: str,
    template_name: str,
    page_title: str,
    images: list[dict] | None = None,
    representative_image: dict | None = None,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
):
    """AI로 틀 필드·본문을 생성해 새 위키 문서를 저장한다."""
    progress = TaskProgress(self, task_label=JOB_GENERATE)
    init_task_context(progress, JOB_GENERATE, wiki_username)

    with failure_logging(progress, retry_step="ai_extract", steps_by_error=UPLOAD_FAILURE_STEPS):
        progress.log(f"작업 시작 — 틀: {template_name}, 제목: {page_title}", step="start")
        progress.log(
            describe_inputs(text, images, representative_image, image_label="AI 이미지"),
            step="start",
        )

        templatedata = _log_templatedata(progress, template_name, verbose=True)
        fields, body_wikitext, ai_title = _extract_fields_and_body(
            progress,
            text=text,
            template_name=template_name,
            images=images,
            templatedata=templatedata,
        )

        doc_title = page_title.strip() or ai_title or f"AutoDoc_{int(time.time())}"
        if representative_image:
            representative = _upload_representative_for_template(
                progress,
                representative_image,
                templatedata,
                page_title=doc_title,
                task_id=self.request.id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
                skip_note="대표 이미지 없이 문서 생성을 계속합니다.",
            )
            if representative:
                image_param, uploaded = representative
                fields[image_param] = uploaded
                progress.log(
                    f"대표 이미지 설정 완료 — {image_param}={uploaded}", step="wiki_upload"
                )

        progress.log(f"미디어위키 업로드 중 — 제목: {doc_title}", step="wiki_upload")
        upload_result = publish_new_page(
            doc_title,
            generate_wikitext(template_name, fields, body_wikitext),
            summary_action="AI 자동 생성",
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


# ─── 디시인사이드 가져오기 ──────────────────────────────────────────────────

DC_IMPORT_FAILURE_STEPS = {DcError: "dc_parse", **UPLOAD_FAILURE_STEPS}


def _fetch_dc_post(progress: TaskProgress, url: str) -> tuple[DcPostData, list[dict], list[str]]:
    """디시 글을 받아 파싱하고 (post, AI에 넘길 이미지, 경고 목록)을 반환한다."""
    progress.log(f"작업 시작 — URL: {url}", step="start")
    parts = parse_dc_url(url)
    progress.log(f"URL 검증 완료 — {parts.gallery_id} #{parts.post_no}", step="validate")

    client = DcClient()
    progress.log("디시 글 HTML 다운로드 중...", step="dc_fetch")
    html = client.get_html(parts.canonical_url)

    progress.log("본문·이미지 파싱 중...", step="dc_parse")
    post = parse_dc_post(html, parts)
    progress.log(
        f"파싱 완료 — 제목={post.title!r}, 이미지 {len(post.images)}장, 첨부 {len(post.attachments)}개",
        step="dc_parse",
    )

    progress.log("이미지 다운로드 중...", step="dc_images")
    images, warnings = download_images(post.images, client)
    for warning in warnings:
        progress.log(warning, level="warn", step="dc_images")
    progress.log(f"이미지 {len(images)}장 AI 전달 준비 완료", step="dc_images")
    return post, images, warnings


@celery_app.task(name="documents.dcimport", **DOCUMENT_TASK_OPTIONS)
def import_dcinside_task(
    self,
    url: str,
    template_name: str,
    page_title: str,
    instruction: str | None = None,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
):
    """디시 글을 가져와 AI로 위키 문서로 변환해 저장한다."""
    progress = TaskProgress(self, task_label=JOB_DCIMPORT)
    init_task_context(progress, JOB_DCIMPORT, wiki_username)

    with failure_logging(
        progress, retry_step="ai_transform", steps_by_error=DC_IMPORT_FAILURE_STEPS
    ):
        post, images, warnings = _fetch_dc_post(progress, url)
        templatedata = _log_templatedata(progress, template_name, verbose=False)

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
        if article.get("fields"):
            progress.log(
                f"틀 '{template_name}' 적용 — fields {len(article['fields'])}개",
                step="ai_transform",
            )
            wikitext = generate_wikitext(template_name, article["fields"], article["wikitext"])
        else:
            wikitext = strip_markdown_artifacts(article["wikitext"])
        progress.log(f"AI 변환 완료 — 위키 제목: {final_title}", step="ai_transform")

        progress.log("미디어위키 업로드 중...", step="wiki_upload")
        upload_result = publish_new_page(
            final_title,
            wikitext,
            summary_action="디시 import",
            task_id=self.request.id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
            source_url=post.source_url,
        )
        log_upload_outcome(progress, upload_result, draft_message=NEW_PAGE_DRAFT_MESSAGE)
        return {
            **upload_summary(upload_result),
            "source_url": post.source_url,
            "source_meta": {
                "gallery_id": post.gallery_id,
                "gallery_name": post.gallery_name,
                "author": post.author,
                "posted_at": post.posted_at,
                "image_count": len(post.images),
            },
            "warnings": warnings,
        }


# ─── 기존 문서 수정 ─────────────────────────────────────────────────────────

APPEND_FAILURE_STEPS = {PageConflictError: "fetch_page", WikiPermissionError: "wiki_upload"}


def _detect_infobox(existing_wikitext: str) -> tuple[str | None, dict, dict | None]:
    """기존 wikitext에서 TemplateData를 가진 첫 틀을 인포박스로 본다.

    (틀 이름, 현재 파라미터, TemplateData). 못 찾으면 (None, {}, None).
    """
    templates = list_templates(existing_wikitext)[:_INFOBOX_SCAN_LIMIT]
    templatedata_by_name = get_templates_data([tpl["name"] for tpl in templates])
    for tpl in templates:
        td = templatedata_by_name.get(tpl["name"])
        if td and td.get("params"):
            return tpl["name"], tpl["params"], td
    return None, {}, None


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
    """AI로 문서 전체 수정본을 만들어 (wikitext, 변경 요약)을 반환한다."""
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
    merged = strip_markdown_artifacts(result.get("wikitext", "")).strip()
    if not merged:
        raise ValueError("AI가 수정된 wikitext를 반환하지 않았습니다.")
    summary = result.get("summary", "")
    progress.log(f"AI 생성 완료 — {len(merged)}자, 요약: {summary}", step="ai_append")
    return merged, summary


@celery_app.task(name="documents.append", **DOCUMENT_TASK_OPTIONS)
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
    """기존 위키 문서를 AI로 편집하고 대표사진·갤러리 이미지를 반영한다."""
    progress = TaskProgress(self, task_label=JOB_APPEND)
    init_task_context(progress, JOB_APPEND, wiki_username)
    task_id = self.request.id
    upload_kwargs = {
        "task_id": task_id,
        "wiki_cookies": wiki_cookies,
        "wiki_username": wiki_username,
    }

    with failure_logging(progress, retry_step="ai_append", steps_by_error=APPEND_FAILURE_STEPS):
        progress.log(f"작업 시작 — 대상 문서: {page_title}", step="start")
        progress.log(describe_inputs(text, images, representative_image, instruction), step="start")

        progress.log("기존 문서 내용 조회 중...", step="fetch_page")
        existing = get_page_wikitext(page_title)
        if existing is None:
            raise PageConflictError(f"페이지 '{page_title}'를 찾을 수 없습니다.")
        progress.log(f"기존 문서 {len(existing)}자 로드 완료", step="fetch_page")

        infobox_name, infobox_params, templatedata = _detect_infobox(existing)
        if infobox_name:
            progress.log(
                f"인포박스 감지 — 틀:{infobox_name}, 필드 {len(infobox_params)}개", step="ai_append"
            )
        else:
            progress.log("인포박스 틀 없음 — 본문 편집만 진행", step="ai_append")

        merged, summary = _edit_page_with_ai(
            progress,
            existing_wikitext=existing,
            text=text,
            instruction=instruction,
            images=images,
            infobox_name=infobox_name,
            templatedata=templatedata,
        )

        if representative_image and infobox_name:
            representative = _upload_representative_for_template(
                progress,
                representative_image,
                templatedata,
                page_title=page_title,
                task_id=task_id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
                skip_note="대표 이미지 없이 계속합니다.",
            )
            if representative:
                image_param, uploaded = representative
                merged, updated = set_infobox_params(
                    merged, infobox_name, {image_param: uploaded}, overwrite=True
                )
                if updated:
                    progress.log(
                        f"대표 이미지 설정 완료 — {image_param}={uploaded}", step="wiki_upload"
                    )

        if images:
            progress.log(f"추가 이미지 {len(images)}장 업로드 중...", step="wiki_upload")
            uploaded_names = upload_gallery_images(images, page_title=page_title, **upload_kwargs)
            if gallery := build_gallery_section(uploaded_names):
                progress.log(f"갤러리 이미지 {len(uploaded_names)}장 추가", step="wiki_upload")
                merged = merged.rstrip() + "\n\n" + gallery + "\n"

        if merged == existing:
            progress.log("변경된 내용이 없습니다.", level="warn", step="wiki_upload")

        progress.log("미디어위키 업로드 중...", step="wiki_upload")
        upload_result = publish_page_edit(page_title, merged, **upload_kwargs)
        log_upload_outcome(progress, upload_result, draft_message=EDIT_PAGE_DRAFT_MESSAGE)
        return {**upload_summary(upload_result), "summary": summary}
