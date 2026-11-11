"""Own-account MCP drafts in the existing web app. Browser decisions require session CSRF."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.core.errors import ApiError
from app.core.http import csrf_key
from app.core.principal import DraftPrincipal
from app.core.redis import get_redis
from app.drafts import listing as draft_listing
from app.drafts import management as draft_management
from app.drafts import publish as publication
from app.drafts import review as draft_review
from app.drafts import service as drafts
from app.integrations.mediawiki import identity as principal
from app.integrations.mediawiki.errors import WikiApiError
from app.services import rate_limit
from app.services.auth import COOKIE_NAME, require_approved_session

router = APIRouter(prefix="/api/mcp-drafts", tags=["mcp-drafts"])


@dataclass(frozen=True)
class Caller:
    principal: DraftPrincipal
    cookies: dict


def _caller(session: dict = Depends(require_approved_session)) -> Caller:
    return Caller(
        principal.resolve(session["username"], session["wiki_cookies"]), session["wiki_cookies"]
    )


def _csrf_key(request: Request) -> str:
    sid = request.cookies.get(COOKIE_NAME)
    if not sid:
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    return csrf_key("mcp:draft:csrf", sid)


def _write_caller(request: Request, session: dict = Depends(require_approved_session)) -> Caller:
    expected = settings.web_public_url
    if (
        request.headers.get("origin") != expected
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        raise ApiError(403, "CSRF_ORIGIN_DENIED", "같은 SFFWiki 화면에서 작업을 다시 실행하세요.")
    token = request.headers.get("x-csrf-token", "")
    known = get_redis().get(_csrf_key(request))
    if isinstance(known, bytes):
        known = known.decode()
    if not known or not token or not secrets.compare_digest(token, known):
        raise ApiError(403, "CSRF_INVALID", "화면을 새로고침한 뒤 다시 실행하세요.")
    rate_limit.check_job(session)
    return _caller(session)


class _Command(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApprovalCommand(_Command):
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approve", "reject"]
    approval_request_id: str = Field(default="", max_length=100)


class PublishCommand(_Command):
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    edit_summary: str = Field(default="SFFWiki 초안 게시", max_length=2000)


class RevalidateCommand(_Command):
    expected_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(default="", max_length=200)
    product_id: str = Field(default="", max_length=300)
    record_hash: str = ""


class DraftTextCommand(_Command):
    expected_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    wikitext: str = Field(min_length=1, max_length=1_000_000)


class EditCommand(DraftTextCommand):
    idempotency_key: str = Field(min_length=1, max_length=200)


def _value_error(exc: ValueError) -> ApiError:
    code = str(exc)
    return ApiError(
        404 if code == "draft_not_found" else 409,
        code,
        "초안을 찾을 수 없습니다."
        if code == "draft_not_found"
        else f"작업을 완료하지 못했습니다: {code}",
    )


@router.get("/csrf")
def csrf(request: Request, response: Response, _session: dict = Depends(require_approved_session)):
    key = _csrf_key(request)
    client = get_redis()
    token = secrets.token_urlsafe(32)
    client.set(key, token, nx=True, ex=min(settings.SESSION_TTL_SEC, 3600))
    response.headers["Cache-Control"] = "no-store"
    known = client.get(key)
    return {"csrf_token": known.decode() if isinstance(known, bytes) else known}


@router.get("/metadata")
def draft_metadata(response: Response, caller: Caller = Depends(_caller)):
    from app.products.schema import CATEGORIES

    response.headers["Cache-Control"] = "private, no-store"
    return {
        "categories": [{"id": key, "label": spec["template"]} for key, spec in CATEGORIES.items()]
    }


@router.get("")
def list_drafts(
    response: Response,
    status: str = "",
    category: str = "",
    title: str = "",
    mode: str = "",
    created_after: str = "",
    created_before: str = "",
    updated_after: str = "",
    updated_before: str = "",
    completed: bool | None = None,
    sort: str = "updated_desc",
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str = "",
    caller: Caller = Depends(_caller),
):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return draft_listing.list_drafts(
            caller.principal,
            caller.cookies,
            status=status,
            category=category,
            title=title,
            mode=mode,
            created_after=created_after,
            created_before=created_before,
            updated_after=updated_after,
            updated_before=updated_before,
            completed=completed,
            sort=sort,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.get("/{draft_id}")
def get_draft(draft_id: str, response: Response, caller: Caller = Depends(_caller)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return draft_management.detail(caller.principal, draft_id, caller.cookies)
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.get("/{draft_id}/preview")
def preview(draft_id: str, response: Response, caller: Caller = Depends(_caller)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        draft = draft_management.require_draft(caller.principal, draft_id)
        return drafts.preview(draft, wiki_cookies=caller.cookies)
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.post("/{draft_id}/revalidate")
def revalidate(draft_id: str, command: RevalidateCommand, caller: Caller = Depends(_write_caller)):
    try:
        return draft_management.revalidate(
            caller.principal,
            draft_id,
            command.expected_content_hash,
            caller.cookies,
            command.idempotency_key,
            product_id=command.product_id,
            record_hash=command.record_hash,
        )
    except ValueError as exc:
        raise _value_error(exc) from exc


def _render(draft: dict, cookies: dict, text: str | None = None):
    try:
        return draft_review.render(draft, cookies, text)
    except WikiApiError as exc:
        raise ApiError(
            503, "WIKI_PREVIEW_UNAVAILABLE", "위키 미리보기를 불러오지 못했습니다. 다시 시도하세요."
        ) from exc


@router.get("/{draft_id}/render")
def render(draft_id: str, response: Response, caller: Caller = Depends(_caller)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _render(draft_management.require_draft(caller.principal, draft_id), caller.cookies)
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.post("/{draft_id}/render")
def render_edit(
    draft_id: str,
    command: DraftTextCommand,
    response: Response,
    caller: Caller = Depends(_write_caller),
):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        draft = draft_review.require_version(
            caller.principal, draft_id, command.expected_content_hash
        )
        result = _render(draft, caller.cookies, command.wikitext)
        return {
            **result,
            "diff": drafts.preview(
                {**draft, "wikitext": command.wikitext}, wiki_cookies=caller.cookies
            )["diff"],
        }
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.post("/{draft_id}/edit")
def edit(
    draft_id: str,
    command: EditCommand,
    response: Response,
    caller: Caller = Depends(_write_caller),
):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return draft_review.save_edit(
            caller.principal,
            draft_id,
            command.expected_content_hash,
            command.wikitext,
            caller.cookies,
            command.idempotency_key,
        )
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.post("/{draft_id}/approval")
def approve(draft_id: str, command: ApprovalCommand, caller: Caller = Depends(_write_caller)):
    try:
        return publication.web_decision(
            caller.principal,
            draft_id,
            command.content_hash,
            caller.cookies,
            command.decision,
            command.approval_request_id,
        )
    except ValueError as exc:
        raise _value_error(exc) from exc


@router.post("/{draft_id}/publish")
async def publish(draft_id: str, command: PublishCommand, caller: Caller = Depends(_write_caller)):
    try:
        return await publication.publish(
            caller.principal, draft_id, command.content_hash, caller.cookies, command.edit_summary
        )
    except ValueError as exc:
        raise _value_error(exc) from exc
