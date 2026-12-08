"""Independent RAG query service with bounded local execution."""

import asyncio
import hmac
import os
import re
import sqlite3
import threading
import uuid
from contextlib import asynccontextmanager, closing, suppress
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from sffwiki_rag.budget import BudgetExceeded, current_budget
from sffwiki_rag.generations import GenerationStore, SourceUnavailable
from sffwiki_rag.index import SUPPORTED_SCHEMAS
from sffwiki_rag.ingress import IntakeRejected, RequestIntake, RequestLimiter, client_network
from sffwiki_rag.metrics import ObserveHTTP, ProcessMetrics, metrics_token, query_observation
from sffwiki_rag.query import answer
from sffwiki_rag.serving import (
    ClientQueryCapacityExceeded,
    QueryCapacityExceeded,
    QueryRuntime,
    ServingSettings,
)
from sffwiki_rag.sessions import Replay, SessionError, SessionStore
from sffwiki_rag.visibility import GuardedJSONResponse, visibility_scope

DEFAULT_INDEX = Path(__file__).resolve().parents[2] / "outputs/rag/index.sqlite"
ERRORS = {
    "session_store_unavailable": (503, "세션 저장소를 사용할 수 없습니다."),
    "sessions_disabled": (503, "이 서버에서 세션 기능을 사용하지 않습니다."),
    "session_token_required": (401, "세션 토큰을 제공해 주세요."),
    "session_not_found": (404, "세션을 찾을 수 없습니다."),
    "session_expired": (410, "세션이 만료되었습니다."),
    "session_head_conflict": (409, "직전에 완료한 턴을 기준으로 요청해 주세요."),
    "session_in_progress": (409, "같은 세션에서 진행 중인 요청이 있습니다."),
    "idempotency_conflict": (409, "같은 요청 키에 다른 질문을 사용할 수 없습니다."),
    "session_source_changed": (409, "자료가 갱신되어 저장된 답변을 다시 표시할 수 없습니다."),
    "session_turn_limit": (409, "이 세션의 질문 수 한도에 도달했습니다."),
    "session_capacity_exceeded": (429, "세션 생성 한도에 도달했습니다."),
    "session_storage_capacity": (503, "세션 저장 한도에 도달했습니다."),
    "session_result_too_large": (503, "이 답변은 세션에 저장할 수 있는 크기를 초과했습니다."),
    "invalid_session_request": (422, "세션 요청의 기준 턴, 문맥 또는 요청 키를 확인해 주세요."),
    "source_unavailable": (503, "공개 상태 정보를 읽을 수 없습니다."),
    "source_stale": (503, "공개 상태 확인이 오래되어 답변을 보류합니다."),
    "source_visibility_changed": (503, "자료의 공개 상태가 변경되어 답변을 보류합니다."),
    "query_deadline_exceeded": (504, "질의 처리 제한 시간을 초과했습니다."),
    "request_rate_limited": (429, "요청 횟수 한도에 도달했습니다. 잠시 후 다시 시도해 주세요."),
    "request_rate_limit_unavailable": (503, "요청 한도를 확인할 수 없습니다. 잠시 후 다시 시도해 주세요."),
    "request_body_too_large": (413, "요청 본문이 너무 큽니다."),
    "request_body_timeout": (408, "요청 본문을 받는 시간이 초과되었습니다."),
    "invalid_request_body": (400, "요청 본문의 길이 정보가 잘못되었습니다."),
    "provider_usage_unavailable": (503, "모델 사용량을 확인할 수 없어 요청을 보류했습니다."),
    "provider_daily_calls_exhausted": (429, "오늘의 모델 호출 한도에 도달했습니다."),
    "provider_monthly_tokens_exhausted": (429, "이번 달의 모델 토큰 예산에 도달했습니다."),
    "provider_request_exceeds_monthly_budget": (
        429,
        "이 질문의 모델 사용량 예약이 월간 한도를 초과합니다.",
    ),
    "provider_call_budget_exhausted": (503, "질의의 모델 호출 한도를 초과했습니다."),
    "query_cancelled": (503, "질의 연결이 종료되어 처리를 취소했습니다."),
    "service_stopping": (503, "서비스가 종료 중입니다. 잠시 후 다시 시도해 주세요."),
    "client_query_capacity_exceeded": (429, "같은 접속에서 동시에 처리할 수 있는 질문 수를 초과했습니다."),
    "query_capacity_exceeded": (429, "동시 처리 한도에 도달했습니다. 잠시 후 다시 시도해 주세요."),
    "index_unavailable": (503, "색인을 읽을 수 없습니다. 색인을 다시 빌드해 주세요."),
}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    mode: Literal["auto", "documents", "slot_example"] = "auto"
    product: str | None = Field(default=None, min_length=1, max_length=160)
    previous_question: str | None = Field(default=None, max_length=500)
    session_id: UUID | None = None
    base_turn_id: UUID | None = None

    def query_inputs(self):
        return self.model_dump(exclude={"session_id", "base_turn_id"})

    @field_validator("question")
    @classmethod
    def strip_question(cls, value):
        if not value.strip():
            raise ValueError("질문을 입력해 주세요.")
        return value.strip()


def session_token(request):
    auth = re.fullmatch(
        r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""), re.I
    )
    if auth is None:
        raise SessionError("session_token_required")
    return auth[1]


def error_response(code, request_id, budget=None, *, retry_after=None):
    status, detail = ERRORS[code]
    headers = {"X-Request-ID": request_id, "Cache-Control": "no-store", "X-RAG-Error-Code": code}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    elif code in {"query_capacity_exceeded", "client_query_capacity_exceeded", "service_stopping"}:
        headers["Retry-After"] = "1"
    content = {"code": code, "detail": detail, "request_id": request_id}
    if budget:
        content["limits"] = budget.snapshot()
    return JSONResponse(status_code=status, content=content, headers=headers)


async def wait_disconnect(request):
    # FastAPI has consumed the validated JSON body before this route runs.
    while True:
        if (await request.receive())["type"] == "http.disconnect":
            return


def create_app(settings=None, transport=None):
    runtime_lock = threading.Lock()
    metrics = ProcessMetrics(ERRORS)

    def runtime():
        with runtime_lock:
            if application.state.runtime is None:
                application.state.runtime = QueryRuntime(
                    settings or ServingSettings.from_env(), transport, metrics
                )
            return application.state.runtime

    def sessions():
        path = os.getenv("RAG_SESSION_DB")
        if not path:
            raise SessionError("sessions_disabled")
        with runtime_lock:
            if application.state.session_store is None:
                application.state.session_store = SessionStore(
                    Path(path), float(os.getenv("RAG_SESSION_TTL_SECONDS", "1800"))
                )
            return application.state.session_store

    @lru_cache(maxsize=1)
    def request_limiter():
        return RequestLimiter.from_env()

    def admit(bucket, host):
        if limiter := request_limiter():
            limiter.consume(bucket, host)

    async def prune_state(store, error_type):
        while True:
            with suppress(error_type):
                await asyncio.to_thread(store.prune)
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(application):
        running = runtime()
        janitors = []
        try:
            if os.getenv("RAG_SESSION_DB"):
                janitors.append(
                    asyncio.create_task(prune_state(await asyncio.to_thread(sessions), SessionError))
                )
            if limiter := await asyncio.to_thread(request_limiter):
                janitors.append(asyncio.create_task(prune_state(limiter, IntakeRejected)))
            yield
        finally:
            for janitor in janitors:
                janitor.cancel()
            await asyncio.gather(*janitors, return_exceptions=True)
            request_limiter.cache_clear()
            await asyncio.to_thread(running.close)
            with runtime_lock:
                application.state.runtime = None
                application.state.session_store = None

    application = FastAPI(title="SFFWiki RAG", lifespan=lifespan)
    application.add_middleware(RequestIntake, admit=admit, error_response=error_response)
    application.add_middleware(ObserveHTTP, metrics=metrics)
    application.state.runtime = None
    application.state.session_store = None

    @application.post("/v1/sessions", status_code=201)
    def create_session():
        request_id = str(uuid.uuid4())
        try:
            result = sessions().create()
        except SessionError as exc:
            return error_response(exc.code, request_id)
        return JSONResponse(
            result,
            status_code=201,
            headers={"X-Request-ID": request_id, "Cache-Control": "no-store"},
        )

    @application.get("/v1/sessions/{session_id}")
    def session_state(session_id: UUID, request: Request):
        request_id = str(uuid.uuid4())
        try:
            token = session_token(request)
            result = sessions().state(str(session_id), token)
        except SessionError as exc:
            return error_response(exc.code, request_id)
        return JSONResponse(
            result, headers={"X-Request-ID": request_id, "Cache-Control": "no-store"}
        )

    application.mount(
        "/assets/rag", StaticFiles(directory=Path(__file__).with_name("web")), name="rag-assets"
    )

    @application.get("/")
    def home():
        return FileResponse(
            Path(__file__).with_name("index.html"),
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            },
        )

    @application.post("/v1/queries")
    async def query(payload: Question, request: Request, response: Response):
        request_id = str(uuid.uuid4())
        index = Path(os.getenv("RAG_INDEX", DEFAULT_INDEX))
        source_context = {}

        inputs = payload.query_inputs()
        key = request.headers.get("Idempotency-Key")
        token = None
        if payload.session_id is not None:
            try:
                token = session_token(request)
            except SessionError as exc:
                return error_response(exc.code, request_id)
            if (
                payload.previous_question is not None
                or key is None
                or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key)
            ):
                return error_response("invalid_session_request", request_id)
        elif key is not None or payload.base_turn_id is not None:
            return error_response("invalid_session_request", request_id)

        def pin_source():
            store_root = os.getenv("RAG_STORE")
            if not store_root:
                return None
            pin = GenerationStore(
                store_root, os.getenv("RAG_VISIBILITY_MAX_AGE_SECONDS", "300")
            ).pin()
            source_context["pin"] = pin
            return pin

        def run_answer(pin, **question_inputs):
            if pin is None:
                return answer(index, **question_inputs)
            with visibility_scope(pin):
                return answer(pin.index, **question_inputs)

        def source_key(pin, version=None):
            if pin is not None:
                pin.check()
                return f"managed:{pin.generation}:{pin.epoch}"
            if version is None:
                version = read_index_version(index)
            return f"snapshot:{index.resolve()}:{version}"

        def run():
            if token is None:
                return run_answer(pin_source(), **inputs)
            execution = current_budget()
            store = sessions()
            base = str(payload.base_turn_id) if payload.base_turn_id else None
            claim = store.reserve(
                str(payload.session_id),
                token,
                key,
                base,
                {**inputs, "base_turn_id": base},
                execution.timeout_seconds + 5,
            )
            if isinstance(claim, Replay):
                pin = pin_source()
                if claim.source_key != source_key(pin):
                    raise SessionError("session_source_changed")
                source_context["replayed"] = True
                return claim.result
            try:
                pin = pin_source()
                execution.check()
                result = run_answer(pin, **{**inputs, "previous_question": claim.previous_question})
                return store.finish(
                    claim,
                    payload.question,
                    result,
                    source_key(pin, result.get("index_version")),
                    execution.check,
                )
            except BaseException:
                with suppress(SessionError):
                    store.release(claim)
                raise

        try:
            peer = client_network(request.client.host if request.client else "")
            budget, future = runtime().submit(request_id, run, client=peer)
        except ClientQueryCapacityExceeded:
            return error_response("client_query_capacity_exceeded", request_id)
        except QueryCapacityExceeded:
            return error_response("query_capacity_exceeded", request_id)
        except BudgetExceeded as exc:
            return error_response(exc.code, request_id, retry_after=exc.retry_after)
        wrapped = asyncio.wrap_future(future)
        # A timed-out HTTP request must still consume a late worker exception.
        wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        disconnected = asyncio.create_task(wait_disconnect(request))
        pin_transferred = False
        try:
            done, _ = await asyncio.wait(
                {wrapped, disconnected},
                timeout=budget.remaining(),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                budget.cancel("query_deadline_exceeded")
                return error_response("query_deadline_exceeded", request_id, budget)
            if disconnected in done:
                budget.cancel("query_cancelled")
                return error_response("query_cancelled", request_id, budget)
            result = wrapped.result()
            budget.check()
            headers = {"X-Request-ID": request_id}
            replayed = bool(source_context.get("replayed"))
            request.state.rag_observation = query_observation(result, replayed)
            if replayed:
                headers["X-Request-ID"] = result["request_id"]
                headers["Idempotency-Replayed"] = "true"
            if payload.session_id is not None:
                headers["Cache-Control"] = "no-store"
            if pin := source_context.get("pin"):
                guarded = GuardedJSONResponse(
                    result,
                    pin,
                    lambda code: error_response(code, request_id, budget),
                    headers=headers,
                )
                pin_transferred = True
                return guarded
            response.headers.update(headers)
            return result
        except SessionError as exc:
            return error_response(exc.code, request_id, budget)
        except SourceUnavailable as exc:
            return error_response(exc.code, request_id, budget)
        except BudgetExceeded as exc:
            budget.cancel(exc.code)
            return error_response(exc.code, request_id, budget, retry_after=exc.retry_after)
        except asyncio.CancelledError:
            budget.cancel()
            raise
        except (sqlite3.DatabaseError, ValueError):
            return error_response("index_unavailable", request_id, budget)
        finally:
            if not pin_transferred:

                def release_pin(_):
                    if pin := source_context.get("pin"):
                        pin.close()

                # The client may leave before the worker has stopped using the index.
                future.add_done_callback(release_pin)
            disconnected.cancel()
            await asyncio.gather(disconnected, return_exceptions=True)

    @application.get("/internal/metrics", include_in_schema=False)
    def internal_metrics(request: Request):
        path = os.getenv("RAG_METRICS_TOKEN_FILE")
        if not path:
            raise HTTPException(404)
        no_store = {"Cache-Control": "no-store"}
        try:
            expected = metrics_token(path)
        except (OSError, ValueError):
            raise HTTPException(503, "운영 지표 자격 파일을 읽을 수 없습니다.", headers=no_store) from None
        provided = request.headers.get("authorization", "").encode("latin-1")
        scheme, _, credential = provided.partition(b" ")
        if scheme.lower() != b"bearer" or not hmac.compare_digest(credential, expected):
            raise HTTPException(401, headers={**no_store, "WWW-Authenticate": "Bearer"})
        return JSONResponse({**metrics.snapshot(), "runtime": runtime().activity()}, headers=no_store)

    @application.get("/health")
    def health():
        try:
            if limiter := request_limiter():
                limiter.check()
        except IntakeRejected as exc:
            return error_response(exc.code, str(uuid.uuid4()))
        if store_root := os.getenv("RAG_STORE"):
            try:
                store = GenerationStore(store_root, os.getenv("RAG_VISIBILITY_MAX_AGE_SECONDS", "300"))
                with store.pin() as pin:
                    pin.check()
                    return {
                        "status": "ready",
                        "source_mode": "managed",
                        "index_version": pin.manifest["index_version"],
                        "generation": pin.generation,
                        "visibility_epoch": pin.epoch,
                    }
            except SourceUnavailable as exc:
                return error_response(exc.code, str(uuid.uuid4()))
        index = Path(os.getenv("RAG_INDEX", DEFAULT_INDEX))
        try:
            version = read_index_version(index)
        except (sqlite3.DatabaseError, ValueError, TypeError) as exc:
            raise HTTPException(503, "색인 준비 필요") from exc
        return {"status": "ready", "source_mode": "frozen_snapshot", "index_version": version}

    return application


def read_index_version(index):
    with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT version,schema_version FROM manifest").fetchone()
        if not row or row[1] not in SUPPORTED_SCHEMAS:
            raise ValueError("index version unavailable")
        return row[0]


app = create_app()
