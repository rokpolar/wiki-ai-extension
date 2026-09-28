"""봇 ingest Celery 작업 (v4 — 다나와 source page + product 후보).

작업은 세 갈래다.

- tick_bot_ingest       : Beat이 주기적으로 호출해 다음 할 일을 큐에 넣는다
- parse_danawa_source   : 다나와 필터 페이지 → 제품 후보 목록
- ingest_product_draft  : 제품 후보 1건 → 스펙 보강 → AI 추출 → 봇 초안

Celery 태스크 이름(`bot.*`)은 라우팅·Beat 설정에서 참조하므로 바꾸지 않는다.
"""

from __future__ import annotations

import redis
import requests
from celery.exceptions import SoftTimeLimitExceeded

from app.ai.client import extract_template_fields
from app.bot.circuit import (
    circuit_status,
    is_fetch_circuit_open,
    is_llm_circuit_open,
    record_fetch_failure,
    record_llm_failure,
)
from app.bot.danawa import DanawaParseError, parse_danawa_search_text
from app.bot.drafts import compute_field_coverage, save_bot_draft
from app.bot.enrich import enrich_product_specs
from app.bot.products import (
    dequeue_next_product,
    get_product_by_id,
    mark_product_deferred,
    mark_product_draft_ready,
    mark_product_failed,
    mark_product_running,
    mark_product_skipped,
    recover_stale_running_products,
    requeue_product,
    upsert_product_candidate,
)
from app.bot.quality import is_wiki_worthy_candidate, is_wiki_worthy_draft
from app.bot.sources import (
    dequeue_next_source_for_parse,
    get_source,
    mark_source_failed,
    mark_source_parsed,
    mark_source_running,
    recover_stale_running_sources,
)
from app.content.template_fields import filter_ai_fields
from app.core.config import settings
from app.integrations.mediawiki import get_template_data
from app.integrations.url_fetcher import UrlFetchError, fetch_url_content
from app.storage.usage import bot_ingest_budget_remaining, record_bot_ingest_skip
from app.tasks.progress import TaskProgress

BOT_JOB_TYPE = "bot_ingest"
BULK_MODE_KEY = "ai_extension:bot:bulk_mode"
BOT_INGEST_QUEUE = "bot_ingest"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


# ─── 대량 수집 모드 ─────────────────────────────────────────────────────────


def is_bulk_mode() -> bool:
    """운영자가 '수집 시작' 버튼을 눌러 대량 수집 모드를 켰는지 확인한다."""
    return bool(_redis().get(BULK_MODE_KEY))


def set_bulk_mode(enabled: bool) -> None:
    """대량 수집 모드를 켜거나 끈다."""
    if enabled:
        _redis().set(BULK_MODE_KEY, "1")
    else:
        _redis().delete(BULK_MODE_KEY)


# ─── AI 지시문 ──────────────────────────────────────────────────────────────

_FIELD_HINTS_BY_TEMPLATE = {
    "GPU": (
        "베이스클럭→base_clock, 부스트클럭→boost_clock, OC클럭→oc_clock, "
        "스트림 프로세서→cuda_cores(또는 stream_processors), 사용전력→tdp, "
        "가로(길이)→length, 두께→thickness, VRAM 대역폭→memory_bandwidth, "
        "메모리 용량/GB→memory_size, 출력단자→outputs, 인터페이스(PCIe)→interface, "
        "권장 파워용량→psu_recommend, 팬 개수→fan_count"
    ),
    "Motherboard": (
        "AMD(소켓.../인텔(소켓...→socket, 칩셋명(AMD B850 등)→chipset, "
        "DDR4/DDR5→memory_type, M-ATX/ATX/M-iTX 폼팩터→form_factor, "
        "M.2 슬롯 수→m2_slots, USB A/C타입 개수→usb_ports, "
        "무선랜(Wi-Fi)→wifi, 블루투스→bluetooth, VGA 연결(PCIe)→pcie_slot"
    ),
}


def _build_ingest_instruction(page_title: str, template_name: str) -> str:
    """봇 수집용 추출 지시문을 만든다. 틀별 필드 매핑 힌트를 덧붙인다."""
    hints = _FIELD_HINTS_BY_TEMPLATE.get(template_name, "")
    hint_line = f" 필드 매핑 힌트: {hints}." if hints else ""
    return (
        f"문서 제목은 '{page_title}'로 고정한다. "
        "다나와 목록·상세 스펙과 공식 스펙을 근거로 작성하고, 가격·판매처 정보는 넣지 않는다. "
        "근거가 부족한 필드는 비우고 추측하지 않는다. "
        "단일 부품(메인보드/그래픽카드) 스펙 문서로 적합한 내용만 작성한다. "
        "스펙 원문의 한국어 항목명을 최대한 templatedata 필드에 매핑해 채운다."
        f"{hint_line} "
        "body_wikitext에는 fields로 이미 채운 수치를 반복하지 말고, "
        "틀 필드로 표현 안 되는 설명이 없으면 빈 문자열로 둔다."
    )


# ─── source 파싱 단계 ───────────────────────────────────────────────────────


def _fetch_source_page(source_id: str, url: str) -> tuple[dict | None, dict | None]:
    """source 페이지를 받아 온다. 실패하면 (None, 태스크 반환값) 을 돌려준다."""
    if is_fetch_circuit_open():
        mark_source_failed(source_id, code="CIRCUIT_FETCH", message="fetch 서킷 오픈")
        return None, {"status": "failed", "code": "CIRCUIT_FETCH"}

    try:
        return fetch_url_content(url), None
    except UrlFetchError as exc:
        if exc.code == "BLOCKED":
            record_fetch_failure()
        mark_source_failed(source_id, code=exc.code, message=str(exc))
        return None, {"status": "failed", "code": exc.code}


def _register_candidates(
    candidates: list[dict],
    *,
    source_id: str,
    source: dict,
    fetched_url: str,
) -> tuple[int, int, int]:
    """후보를 품질 게이트에 통과시켜 등록하고 (등록, 제외, 중복) 건수를 반환한다."""
    created = skipped = duplicate = 0

    for candidate in candidates:
        worthy, _reason = is_wiki_worthy_candidate(
            page_title=candidate["page_title"],
            source_specs_text=candidate["source_specs_text"],
            template=source["template"],
        )
        if not worthy:
            skipped += 1
            continue

        registered = upsert_product_candidate(
            source_id=source_id,
            template=source["template"],
            page_title=candidate["page_title"],
            source_title=candidate["source_title"],
            source_specs_text=candidate["source_specs_text"],
            source_url=fetched_url,
            source_product_url=candidate.get("source_product_url") or "",
            trusted_domains=source.get("trusted_domains") or [],
        )
        if registered is None:
            duplicate += 1
        else:
            created += 1

    return created, skipped, duplicate


# ─── product ingest 단계 ────────────────────────────────────────────────────


def _deferral_reason(product_id: str) -> dict | None:
    """지금 AI를 호출할 수 없는 사유가 있으면 미뤄 두고 태스크 반환값을 돌려준다."""
    if bot_ingest_budget_remaining() <= 0:
        record_bot_ingest_skip("daily_limit")
        mark_product_deferred(product_id, code="DAILY_LIMIT", message="일일 API 한도 도달")
        return {"status": "deferred", "code": "DAILY_LIMIT"}

    if is_llm_circuit_open():
        mark_product_deferred(product_id, code="CIRCUIT_LLM", message="LLM 서킷 오픈")
        return {"status": "deferred", "code": "CIRCUIT_LLM"}

    return None


def _collect_specs(progress: TaskProgress, product: dict) -> str:
    """다나와 상세·공식 스펙을 보강해 AI에 넘길 스펙 텍스트를 만든다."""
    progress.log("다나와 상세·공식 스펙 보강 시도...", step="enrich")
    combined_text, official_urls = enrich_product_specs(
        page_title=product["page_title"],
        base_specs_text=product.get("source_specs_text") or "",
        trusted_domains=product.get("trusted_domains") or [],
        source_product_url=product.get("source_product_url") or "",
        max_urls=settings.BOT_MAX_ENRICH_URLS,
    )
    if official_urls:
        progress.log(f"공식 URL {len(official_urls)}건 보강", step="enrich")
    return combined_text


def _extract_for_product(
    progress: TaskProgress,
    *,
    product_id: str,
    page_title: str,
    template_name: str,
    combined_text: str,
    templatedata: dict | None,
) -> tuple[dict | None, dict | None]:
    """AI로 필드를 추출한다. 실패하면 (None, 태스크 반환값) 을 돌려준다."""
    progress.log("OpenRouter 추출 중 (nemotron→gemma)...", step="ai_extract")
    try:
        extracted = extract_template_fields(
            text=combined_text,
            template_name=template_name,
            instruction=_build_ingest_instruction(page_title, template_name),
            images=None,
            templatedata=templatedata,
            progress=progress,
            llm_profile="bot",
        )
    except (requests.RequestException, ValueError) as exc:
        record_llm_failure()
        mark_product_failed(product_id, code="LLM_ERROR", message=str(exc))
        progress.log_error(exc, step="ai_extract")
        return None, {"status": "failed", "code": "LLM_ERROR"}

    return extracted, None


def _register_tasks(celery_app):
    """세 봇 태스크를 celery_app에 등록하고 태스크 함수들을 반환한다."""

    @celery_app.task(name="bot.tick_ingest", bind=True)
    def tick_bot_ingest(self):
        """Beat — source page 파싱 또는 product ingest 1건(대량 모드는 다건) enqueue."""
        if not settings.BOT_INGEST_ENABLED:
            return {"status": "disabled"}

        recover_stale_running_sources()
        recover_stale_running_products()

        if bot_ingest_budget_remaining() <= 0:
            return {"status": "daily_limit_reached", "remaining": 0}

        if is_fetch_circuit_open() or is_llm_circuit_open():
            return {"status": "circuit_open", **circuit_status()}

        # source 파싱이 있으면 먼저 처리해 제품 후보를 채운다
        source_id = dequeue_next_source_for_parse()
        if source_id and mark_source_running(source_id):
            parse_danawa_source_task.apply_async(
                kwargs={"source_id": source_id},
                queue=BOT_INGEST_QUEUE,
                countdown=1,
            )
            return {"status": "enqueued_source", "source_id": source_id}

        bulk = is_bulk_mode()
        enqueued = _enqueue_products(bulk)
        if enqueued:
            return {"status": "enqueued_product", "product_ids": enqueued, "bulk_mode": bulk}
        return {"status": "idle", "bulk_mode": bulk}

    def _enqueue_products(bulk: bool) -> list[str]:
        """처리할 제품 후보를 큐에 넣고 넣은 product_id 목록을 반환한다.

        평소에는 1건만, 대량 모드에서는 BOT_BULK_MAX_INFLIGHT건까지 예약한다.
        """
        max_enqueue = settings.BOT_BULK_MAX_INFLIGHT if bulk else 1
        base_countdown = 0 if bulk else max(0, settings.BOT_SEED_INTERVAL_SEC - 1)
        stagger = 2 if bulk else 0

        enqueued: list[str] = []
        for index in range(max_enqueue):
            if bot_ingest_budget_remaining() <= 0:
                break
            product_id = dequeue_next_product()
            if not product_id or not mark_product_running(product_id):
                break
            ingest_product_draft_task.apply_async(
                kwargs={"product_id": product_id},
                queue=BOT_INGEST_QUEUE,
                countdown=base_countdown + index * stagger,
            )
            enqueued.append(product_id)
        return enqueued

    @celery_app.task(
        name="bot.parse_danawa_source",
        bind=True,
        soft_time_limit=settings.BOT_INGEST_SOFT_TIME_LIMIT,
        time_limit=settings.BOT_INGEST_TIME_LIMIT,
    )
    def parse_danawa_source_task(self, source_id: str):
        """다나와 필터 URL → product 후보 큐 생성."""
        progress = TaskProgress(self, task_label="bot_parse")
        progress.set_context(username="bot", job_type=BOT_JOB_TYPE, queue_id=source_id)

        source = get_source(source_id)
        if not source:
            return {"status": "skipped", "reason": "source_not_found"}

        try:
            progress.log(f"다나와 source 파싱 — {source_id}", step="danawa_parse")

            fetched, failure = _fetch_source_page(source_id, source["url"])
            if failure:
                return failure

            candidates = parse_danawa_search_text(
                fetched["text"],
                product_filter=source.get("product_filter") or {},
            )
            created, skipped, duplicate = _register_candidates(
                candidates,
                source_id=source_id,
                source=source,
                fetched_url=fetched["url"],
            )

            progress.log(
                f"제품 후보 {len(candidates)}건 추출 "
                f"(적합 {created}건, 제외 {skipped}건, 중복제외 {duplicate}건)",
                step="danawa_parse",
            )
            mark_source_parsed(source_id, products_found=created)
            progress.log(f"source 파싱 완료 — 후보 {created}건", step="done", level="success")
            return {"status": "success", "products_found": created}

        except DanawaParseError as exc:
            mark_source_failed(source_id, code=exc.code, message=str(exc))
            progress.log(str(exc), level="error", step="danawa_parse")
            return {"status": "failed", "code": exc.code}
        except SoftTimeLimitExceeded as exc:
            mark_source_failed(source_id, code="PARSE_TIMEOUT", message=str(exc))
            return {"status": "failed", "code": "PARSE_TIMEOUT"}
        except Exception as exc:
            mark_source_failed(source_id, code="UNKNOWN", message=str(exc))
            progress.log_error(exc, step="error")
            return {"status": "failed", "code": "UNKNOWN"}

    @celery_app.task(
        name="bot.ingest_product_draft",
        bind=True,
        soft_time_limit=settings.BOT_INGEST_SOFT_TIME_LIMIT,
        time_limit=settings.BOT_INGEST_TIME_LIMIT,
    )
    def ingest_product_draft_task(self, product_id: str):
        """product 1건: 다나와 스펙 + 공식 보강 → OpenRouter → bot_draft."""
        progress = TaskProgress(self, task_label="bot_ingest")
        progress.set_context(username="bot", job_type=BOT_JOB_TYPE, queue_id=product_id)

        product = get_product_by_id(product_id)
        if not product:
            return {"status": "skipped", "reason": "product_not_found"}

        template_name = product["template"]
        page_title = product["page_title"]

        try:
            progress.log(f"봇 ingest — {page_title} ({template_name})", step="start")

            if deferred := _deferral_reason(product_id):
                return deferred

            worthy, skip_reason = is_wiki_worthy_candidate(
                page_title=page_title,
                source_specs_text=product.get("source_specs_text") or "",
                template=template_name,
            )
            if not worthy:
                mark_product_skipped(product_id, code="NOT_WIKI_WORTHY", message=skip_reason)
                progress.log(f"위키 부적합 — {skip_reason}", step="quality_gate", level="warning")
                return {"status": "skipped", "code": "NOT_WIKI_WORTHY", "reason": skip_reason}

            combined_text = _collect_specs(progress, product)

            progress.log(f"TemplateData 조회 — {template_name}", step="templatedata")
            templatedata = get_template_data(template_name)

            extracted, failure = _extract_for_product(
                progress,
                product_id=product_id,
                page_title=page_title,
                template_name=template_name,
                combined_text=combined_text,
                templatedata=templatedata,
            )
            if failure:
                return failure

            fields = filter_ai_fields(extracted.get("fields", {}), templatedata)
            body_wikitext = (extracted.get("body_wikitext") or "").strip()
            if not fields and not body_wikitext:
                mark_product_failed(
                    product_id, code="JSON_INVALID", message="추출 결과가 비어 있습니다."
                )
                return {"status": "failed", "code": "JSON_INVALID"}

            draft_ok, draft_reason = is_wiki_worthy_draft(
                fields=fields,
                body_wikitext=body_wikitext,
                coverage=compute_field_coverage(fields, templatedata),
                template=template_name,
            )
            if not draft_ok:
                mark_product_skipped(product_id, code="LOW_QUALITY", message=draft_reason)
                progress.log(
                    f"초안 품질 미달 — {draft_reason}", step="quality_gate", level="warning"
                )
                return {"status": "skipped", "code": "LOW_QUALITY", "reason": draft_reason}

            progress.log("bot_draft 저장 중...", step="save_draft")
            draft = save_bot_draft(
                product_id=product_id,
                source_id=product["source_id"],
                page_title=page_title,
                template_name=template_name,
                fields=fields,
                body_wikitext=body_wikitext,
                source_url=product.get("source_url") or "",
                source_text=combined_text,
                source_title=product.get("source_title") or page_title,
                templatedata=templatedata,
            )
            mark_product_draft_ready(product_id, draft["draft_id"])
            progress.log(
                f"초안 저장 — draft_id={draft['draft_id']}, "
                f"coverage={draft['coverage'].get('coverage_pct')}%",
                step="done",
                level="success",
            )
            return {
                "status": "success",
                "draft_id": draft["draft_id"],
                "coverage_pct": draft["coverage"].get("coverage_pct"),
            }

        except SoftTimeLimitExceeded as exc:
            mark_product_failed(product_id, code="LLM_TIMEOUT", message=str(exc))
            return {"status": "failed", "code": "LLM_TIMEOUT"}
        except Exception as exc:
            mark_product_failed(product_id, code="UNKNOWN", message=str(exc))
            progress.log_error(exc, step="error")
            return {"status": "failed", "code": "UNKNOWN"}

    return tick_bot_ingest, ingest_product_draft_task, parse_danawa_source_task


# ─── 초안 승인·재수집 (운영자 API에서 호출) ─────────────────────────────────


def publish_bot_draft_to_wiki(
    draft: dict,
    *,
    wiki_cookies: dict,
    wiki_username: str,
    task_id: str,
    representative_image: dict | None = None,
) -> dict:
    """승인된 봇 초안을 위키에 저장한다. 대표 이미지가 있고 사진 필드가 비었으면 채워 넣는다."""
    from app.integrations.mediawiki import (
        find_representative_image_param,
        get_template_data,
        upload_representative_image,
        upload_to_mediawiki,
    )

    fields = dict(draft.get("fields") or {})
    template_name = draft["template_name"]
    page_title = draft["page_title"]

    if representative_image:
        image_param = find_representative_image_param(get_template_data(template_name))
        if not str(fields.get(image_param) or "").strip():
            uploaded_name = upload_representative_image(
                representative_image,
                page_title=page_title,
                task_id=task_id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
            )
            if uploaded_name:
                fields[image_param] = uploaded_name

    return upload_to_mediawiki(
        doc_title=page_title,
        template_name=template_name,
        fields=fields,
        body_wikitext=draft.get("body_wikitext") or "",
        task_id=task_id,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
    )


def recollect_seed_for_draft(draft: dict) -> bool:
    """초안에 연결된 제품을 pending으로 되돌려 재수집을 예약한다."""
    product_id = draft.get("product_id") or draft.get("seed_id")
    if not product_id:
        return False
    return requeue_product(product_id)
