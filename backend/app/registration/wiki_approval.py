from __future__ import annotations

from dataclasses import dataclass

import requests

from app.core.config import settings
from app.services.auth import wiki_api_url


class WikiApprovalError(RuntimeError):
    pass


@dataclass(frozen=True)
class ApprovalResult:
    username: str
    removed_groups: tuple[str, ...]
    final_groups: tuple[str, ...]


class WikiApprovalClient:
    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        username: str | None = None,
        password: str | None = None,
    ):
        self.session = session or requests.Session()
        self.username = username if username is not None else settings.MW_APPROVAL_USERNAME
        self.password = password if password is not None else settings.MW_APPROVAL_PASSWORD
        self.api_url = wiki_api_url()
        self._authenticated = False

    def _api(self, *, method: str = "GET", **params) -> dict:
        params.setdefault("format", "json")
        params.setdefault("formatversion", "2")
        try:
            if method == "POST":
                response = self.session.post(self.api_url, data=params, timeout=15)
            else:
                response = self.session.get(self.api_url, params=params, timeout=15)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise WikiApprovalError(f"MediaWiki API 요청 실패: {exc}") from exc
        if payload.get("error"):
            error = payload["error"]
            raise WikiApprovalError(
                f"MediaWiki API 오류 {error.get('code', 'unknown')}: "
                f"{error.get('info', 'unknown error')}"
            )
        return payload

    def login(self) -> None:
        if self._authenticated:
            return
        if not self.username or not self.password:
            raise WikiApprovalError("MW_APPROVAL_USERNAME/PASSWORD가 설정되지 않았습니다.")
        if "@" not in self.username:
            raise WikiApprovalError(
                "MW_APPROVAL_USERNAME은 Bot Password 로그인명(계정명@봇이름)이어야 합니다."
            )
        token_payload = self._api(
            action="query",
            meta="tokens",
            type="login",
        )
        token = token_payload.get("query", {}).get("tokens", {}).get("logintoken")
        if not token:
            raise WikiApprovalError("MediaWiki 로그인 토큰을 받지 못했습니다.")
        result = self._api(
            method="POST",
            action="login",
            lgname=self.username,
            lgpassword=self.password,
            lgtoken=token,
        ).get("login", {})
        if result.get("result") != "Success":
            raise WikiApprovalError(
                f"Bot Password 로그인 실패: {result.get('reason') or result.get('result')}"
            )
        self._authenticated = True

    def list_pending_users(self) -> list[str]:
        users: list[str] = []
        continuation: dict[str, str] = {}
        while True:
            payload = self._api(
                action="query",
                list="allusers",
                augroup="pending",
                aulimit="max",
                **continuation,
            )
            users.extend(
                item["name"]
                for item in payload.get("query", {}).get("allusers", [])
                if item.get("name")
            )
            if "continue" not in payload:
                break
            continuation = payload["continue"]
        return users

    def user_groups(self, username: str) -> tuple[str, tuple[str, ...]]:
        payload = self._api(
            action="query",
            list="users",
            ususers=username,
            usprop="groups",
        )
        users = payload.get("query", {}).get("users", [])
        if not users or users[0].get("missing"):
            raise WikiApprovalError(f"존재하지 않는 위키 계정입니다: {username}")
        canonical = users[0].get("name") or username
        groups = tuple(users[0].get("groups") or ())
        return canonical, groups

    def remove_pending(self, username: str, *, reason: str) -> ApprovalResult:
        self.login()
        canonical, groups = self.user_groups(username)
        if "pending" not in groups:
            raise WikiApprovalError(f"{canonical} 계정이 pending 그룹에 없습니다.")
        token_payload = self._api(
            action="query",
            meta="tokens",
            type="csrf",
        )
        token = token_payload.get("query", {}).get("tokens", {}).get("csrftoken")
        if not token:
            raise WikiApprovalError("MediaWiki CSRF 토큰을 받지 못했습니다.")
        result = self._api(
            method="POST",
            action="userrights",
            user=canonical,
            remove="pending",
            reason=reason,
            token=token,
        ).get("userrights", {})
        removed = tuple(result.get("removed") or ())
        if "pending" not in removed:
            raise WikiApprovalError(
                f"MediaWiki가 pending 제거를 확인하지 않았습니다: removed={removed!r}"
            )
        final_canonical, final_groups = self.user_groups(canonical)
        if "pending" in final_groups:
            raise WikiApprovalError("승인 API 성공 후에도 pending 그룹이 남아 있습니다.")
        return ApprovalResult(final_canonical, removed, final_groups)
