"""부품 수집 봇 Celery 작업.

- bot.tick_ingest          : Beat이 주기적으로 호출해 다음 할 일을 큐에 넣는다
- bot.parse_danawa_source  : 다나와 목록 페이지 → 제품 후보 목록
- bot.ingest_product_draft : 제품 후보 1건 → 스펙 보강 → AI 추출 → 봇 초안
"""

from __future__ import annotations

import logging

import requests
from celery.exceptions import SoftTimeLimitExceeded

from app.ai.client import extract_template_fields
from app.bot import products, sources
from app.bot.circuit import (
    circuit_status,
    is_bulk_mode,
    is_fetch_circuit_open,
    is_llm_circuit_open,
    record_fetch_failure,
    record_llm_failure,
)
from app.bot.danawa import DanawaParseError, parse_danawa_search_text
from app.bot.drafts import compute_field_coverage, save_bot_draft
from app.bot.enrich import enrich_product_specs
from app.bot.quality import is_wiki_worthy_candidate, is_wiki_worthy_draft
from app.celery_app import QUEUE_BOT, celery_app
from app.content.template_fields import filter_ai_fields
from app.core.config import settings
from app.integrations.mediawiki import get_template_data
from app.integrations.url_fetcher import UrlFetchError, fetch_url_content
from app.storage.usage import BOT_JOB_TYPE, bot_ingest_budget_remaining, record_bot_ingest_skip
from app.tasks.progress import TaskProgress

logger = logging.getLogger(__name__)

# 대량 모드에서 연달아 예약하는 작업 사이 간격(초)
BULK_STAGGER_SEC = 2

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


class _Outcome(Exception):
    """작업을 도중에 끝내며 반환할 결과를 전달한다 (정상 흐름 제어용)."""

    def __init__(self, result: dict):
        super().__init__(result.get("status"))
        self.result = result


def build_ingest_instruction(page_title: str, template_name: str) -> str:
    """봇 수집용 추출 지시문. 틀별 필드 매핑 힌트를 덧붙인다."""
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


# ─── tick ──────────────────────────────────────────────────────────────────


def _enqueue_products(bulk: bool) -> list[str]:
    """처리할 제품 후보를 예약한다. 평소에는 1건, 대량 모드에서는 BOT_BULK_MAX_INFLIGHT건까지."""
    max_enqueue = settings.BOT_BULK_MAX_INFLIGHT if bulk else 1
    base_countdown = 0 if bulk else max(0, settings.BOT_PRODUCT_INTERVAL_SEC - 1)
    stagger = BULK_STAGGER_SEC if bulk else 0

    enqueued: list[str] = []
    for index in range(max_enqueue):
        if bot_ingest_budget_remaining() <= 0:
            break
        product_id = products.dequeue_next_product()
        if not product_id or not products.mark_product_running(product_id):
            break
        ingest_product_draft_task.apply_async(
            kwargs={"product_id": product_id},
            queue=QUEUE_BOT,
            countdown=base_countdown + index * stagger,
        )
        enqueued.append(product_id)
    return enqueued


@celery_app.task(name="bot.tick_ingest")
def tick_bot_ingest() -> dict:
    """source 파싱이 필요하면 그것부터, 아니면 제품 ingest를 예약한다."""
    if not settings.BOT_INGEST_ENABLED:
        return {"status": "disabled"}

    sources.recover_stale_running_sources()
    products.recover_stale_running_products()

    if bot_ingest_budget_remaining() <= 0:
        return {"status": "daily_limit_reached", "remaining": 0}
    if is_fetch_circuit_open() or is_llm_circuit_open():
        return {"status": "circuit_open", **circuit_status()}

    source_id = sources.dequeue_next_source_for_parse()
    if source_id and sources.mark_source_running(source_id):
        parse_danawa_source_task.apply_async(
            kwargs={"source_id": source_id}, queue=QUEUE_BOT, countdown=1
        )
        return {"status": "enqueued_source", "source_id": source_id}

    bulk = is_bulk_mode()
    if enqueued := _enqueue_products(bulk):
        return {"status": "enqueued_product", "product_ids": enqueued, "bulk_mode": bulk}
    return {"status": "idle", "bulk_mode": bulk}


# ─── source 파싱 ───────────────────────────────────────────────────────────


def _fetch_source_page(source_id: str, url: str) -> dict:
    if is_fetch_circuit_open():
        sources.mark_source_failed(source_id, code="CIRCUIT_FETCH", message="fetch 서킷 오픈")
        raise _Outcome({"status": "failed", "code": "CIRCUIT_FETCH"})
    try:
        return fetch_url_content(url)
    except UrlFetchError as exc:
        if exc.code == "BLOCKED":
            record_fetch_failure()
        sources.mark_source_failed(source_id, code=exc.code, message=str(exc))
        raise _Outcome({"status": "failed", "code": exc.code}) from exc


def _register_candidates(
    candidates: list[dict], *, source: dict, fetched_url: str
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
        registered = products.upsert_product_candidate(
            source_id=source["source_id"],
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


@celery_app.task(
    name="bot.parse_danawa_source",
    bind=True,
    soft_time_limit=settings.BOT_INGEST_SOFT_TIME_LIMIT,
    time_limit=settings.BOT_INGEST_TIME_LIMIT,
)
def parse_danawa_source_task(self, source_id: str) -> dict:
    """다나와 목록 URL → 제품 후보 등록."""
    progress = TaskProgress(self, task_label="bot_parse")
    progress.set_context(username="bot", job_type=BOT_JOB_TYPE, queue_id=source_id)

    source = sources.get_source(source_id)
    if not source:
        return {"status": "skipped", "reason": "source_not_found"}

    try:
        progress.log(f"다나와 source 파싱 — {source_id}", step="danawa_parse")
        fetched = _fetch_source_page(source_id, source["url"])
        candidates = parse_danawa_search_text(
            fetched["text"], product_filter=source.get("product_filter") or {}
        )
        created, skipped, duplicate = _register_candidates(
            candidates, source=source, fetched_url=fetched["url"]
        )
        progress.log(
            f"제품 후보 {len(candidates)}건 추출 "
            f"(적합 {created}건, 제외 {skipped}건, 중복제외 {duplicate}건)",
            step="danawa_parse",
        )
        sources.mark_source_parsed(source_id, products_found=created)
        progress.log(f"source 파싱 완료 — 후보 {created}건", step="done", level="success")
        return {"status": "success", "products_found": created}
    except _Outcome as outcome:
        return outcome.result
    except DanawaParseError as exc:
        sources.mark_source_failed(source_id, code=exc.code, message=str(exc))
        progress.log(str(exc), level="error", step="danawa_parse")
        return {"status": "failed", "code": exc.code}
    except SoftTimeLimitExceeded as exc:
        sources.mark_source_failed(source_id, code="PARSE_TIMEOUT", message=str(exc))
        return {"status": "failed", "code": "PARSE_TIMEOUT"}
    except Exception as exc:
        logger.exception("다나와 source 파싱 실패 (%s)", source_id)
        sources.mark_source_failed(source_id, code="UNKNOWN", message=str(exc))
        progress.log_error(exc, step="error")
        return {"status": "failed", "code": "UNKNOWN"}


# ─── 제품 ingest ───────────────────────────────────────────────────────────


def _ensure_can_call_llm(product_id: str) -> None:
    """일일 한도·LLM 서킷 때문에 지금 AI를 부를 수 없으면 미뤄 두고 작업을 끝낸다."""
    if bot_ingest_budget_remaining() <= 0:
        record_bot_ingest_skip("daily_limit")
        products.mark_product_deferred(product_id, code="DAILY_LIMIT", message="일일 API 한도 도달")
        raise _Outcome({"status": "deferred", "code": "DAILY_LIMIT"})
    if is_llm_circuit_open():
        products.mark_product_deferred(product_id, code="CIRCUIT_LLM", message="LLM 서킷 오픈")
        raise _Outcome({"status": "deferred", "code": "CIRCUIT_LLM"})


def _skip(progress: TaskProgress, product_id: str, code: str, reason: str, label: str) -> None:
    products.mark_product_skipped(product_id, code=code, message=reason)
    progress.log(f"{label} — {reason}", step="quality_gate", level="warn")
    raise _Outcome({"status": "skipped", "code": code, "reason": reason})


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


def _extract(
    progress: TaskProgress, product: dict, combined_text: str, templatedata: dict | None
) -> tuple[dict, str]:
    """AI로 (fields, body_wikitext)를 추출한다. 실패하면 LLM 서킷에 기록하고 작업을 끝낸다."""
    progress.log("OpenRouter 추출 중 (봇 모델)...", step="ai_extract")
    try:
        extracted = extract_template_fields(
            text=combined_text,
            template_name=product["template"],
            instruction=build_ingest_instruction(product["page_title"], product["template"]),
            templatedata=templatedata,
            progress=progress,
            llm_profile="bot",
        )
    except (requests.RequestException, ValueError) as exc:
        record_llm_failure()
        products.mark_product_failed(product["product_id"], code="LLM_ERROR", message=str(exc))
        progress.log_error(exc, step="ai_extract")
        raise _Outcome({"status": "failed", "code": "LLM_ERROR"}) from exc

    fields = filter_ai_fields(extracted.get("fields", {}), templatedata)
    body_wikitext = (extracted.get("body_wikitext") or "").strip()
    if not fields and not body_wikitext:
        products.mark_product_failed(
            product["product_id"], code="JSON_INVALID", message="추출 결과가 비어 있습니다."
        )
        raise _Outcome({"status": "failed", "code": "JSON_INVALID"})
    return fields, body_wikitext


def _ingest(progress: TaskProgress, product: dict) -> dict:
    product_id = product["product_id"]
    template_name = product["template"]
    page_title = product["page_title"]
    progress.log(f"봇 ingest — {page_title} ({template_name})", step="start")

    _ensure_can_call_llm(product_id)
    worthy, reason = is_wiki_worthy_candidate(
        page_title=page_title,
        source_specs_text=product.get("source_specs_text") or "",
        template=template_name,
    )
    if not worthy:
        _skip(progress, product_id, "NOT_WIKI_WORTHY", reason, "위키 부적합")

    combined_text = _collect_specs(progress, product)
    progress.log(f"TemplateData 조회 — {template_name}", step="templatedata")
    templatedata = get_template_data(template_name)
    fields, body_wikitext = _extract(progress, product, combined_text, templatedata)

    draft_ok, draft_reason = is_wiki_worthy_draft(
        fields=fields,
        body_wikitext=body_wikitext,
        coverage=compute_field_coverage(fields, templatedata),
        template=template_name,
    )
    if not draft_ok:
        _skip(progress, product_id, "LOW_QUALITY", draft_reason, "초안 품질 미달")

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
    products.mark_product_draft_ready(product_id, draft["draft_id"])
    coverage_pct = draft["coverage"].get("coverage_pct")
    progress.log(
        f"초안 저장 — draft_id={draft['draft_id']}, coverage={coverage_pct}%",
        step="done",
        level="success",
    )
    return {"status": "success", "draft_id": draft["draft_id"], "coverage_pct": coverage_pct}


@celery_app.task(
    name="bot.ingest_product_draft",
    bind=True,
    soft_time_limit=settings.BOT_INGEST_SOFT_TIME_LIMIT,
    time_limit=settings.BOT_INGEST_TIME_LIMIT,
)
def ingest_product_draft_task(self, product_id: str) -> dict:
    """제품 1건: 다나와 스펙 + 공식 보강 → OpenRouter → 봇 초안."""
    progress = TaskProgress(self, task_label="bot_ingest")
    progress.set_context(username="bot", job_type=BOT_JOB_TYPE, queue_id=product_id)

    product = products.get_product(product_id)
    if not product:
        return {"status": "skipped", "reason": "product_not_found"}

    try:
        return _ingest(progress, product)
    except _Outcome as outcome:
        return outcome.result
    except SoftTimeLimitExceeded as exc:
        products.mark_product_failed(product_id, code="LLM_TIMEOUT", message=str(exc))
        return {"status": "failed", "code": "LLM_TIMEOUT"}
    except Exception as exc:
        logger.exception("봇 ingest 실패 (%s)", product_id)
        products.mark_product_failed(product_id, code="UNKNOWN", message=str(exc))
        progress.log_error(exc, step="error")
        return {"status": "failed", "code": "UNKNOWN"}
