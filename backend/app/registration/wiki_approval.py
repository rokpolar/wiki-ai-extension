"""Query pending Wiki users and remove the pending group with a Bot Password account."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.config import settings
from app.integrations.mediawiki import WikiApi, WikiApiError
from app.registration.matcher import normalize_wiki_username

PENDING_GROUP = "pending"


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
        api: WikiApi | None = None,
        username: str | None = None,
        password: str | None = None,
    ):
        self.api = api or WikiApi()
        self.username = settings.MW_APPROVAL_USERNAME if username is None else username
        self.password = settings.MW_APPROVAL_PASSWORD if password is None else password
        self._authenticated = False

    def _call(self, method: str, **params) -> dict:
        try:
            return self.api.post(**params) if method == "POST" else self.api.get(**params)
        except WikiApiError as exc:
            raise WikiApprovalError(str(exc)) from exc

    def login(self) -> None:
        if self._authenticated:
            return
        if not self.username or not self.password:
            raise WikiApprovalError("MW_APPROVAL_USERNAME/PASSWORD가 설정되지 않았습니다.")
        if "@" not in self.username:
            raise WikiApprovalError(
                "MW_APPROVAL_USERNAME은 Bot Password 로그인명(계정명@봇이름)이어야 합니다."
            )
        try:
            token = self.api.token("login")
        except WikiApiError as exc:
            raise WikiApprovalError(str(exc)) from exc
        result = self._call(
            "POST", action="login", lgname=self.username, lgpassword=self.password, lgtoken=token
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
            payload = self._call(
                "GET",
                action="query",
                list="allusers",
                augroup=PENDING_GROUP,
                aulimit="max",
                **continuation,
            )
            users.extend(
                item["name"]
                for item in payload.get("query", {}).get("allusers", [])
                if item.get("name")
            )
            if "continue" not in payload:
                return users
            continuation = payload["continue"]

    def user_groups(self, username: str) -> tuple[str, tuple[str, ...]]:
        payload = self._call("GET", action="query", list="users", ususers=username, usprop="groups")
        users = payload.get("query", {}).get("users", [])
        if not users or users[0].get("missing"):
            raise WikiApprovalError(f"존재하지 않는 위키 계정입니다: {username}")
        return users[0].get("name") or username, tuple(users[0].get("groups") or ())

    def remove_pending(self, username: str, *, reason: str) -> ApprovalResult:
        """Remove the pending group, then read the groups again to verify removal."""
        self.login()
        canonical, groups = self.user_groups(username)
        if PENDING_GROUP not in groups:
            raise WikiApprovalError(f"{canonical} 계정이 pending 그룹에 없습니다.")
        try:
            token = self.api.token("userrights")
        except WikiApiError as exc:
            raise WikiApprovalError(str(exc)) from exc
        result = self._call(
            "POST",
            action="userrights",
            user=canonical,
            remove=PENDING_GROUP,
            reason=reason,
            token=token,
        ).get("userrights", {})
        removed = tuple(result.get("removed") or ())
        if PENDING_GROUP not in removed:
            raise WikiApprovalError(
                f"MediaWiki가 pending 제거를 확인하지 않았습니다: removed={removed!r}"
            )
        final_name, final_groups = self.user_groups(canonical)
        if PENDING_GROUP in final_groups:
            raise WikiApprovalError("승인 API 성공 후에도 pending 그룹이 남아 있습니다.")
        return ApprovalResult(final_name, removed, final_groups)

    def reconcile_attempt(self, attempt: dict) -> dict:
        """Require our unique rights-log entry; pending absence alone proves nothing."""
        self.login()
        canonical, groups = self.user_groups(attempt["username"])
        started = datetime.fromtimestamp(attempt["created_at"] - 5, UTC).isoformat()
        continuation = {}
        actor = normalize_wiki_username(self.username.split("@", 1)[0])
        marker = "attempt=" + attempt["attempt_id"]
        matches = []
        for _ in range(10):
            payload = self._call(
                "GET",
                action="query",
                list="logevents",
                letype="rights",
                letitle="User:" + canonical,
                leprop="ids|title|type|user|timestamp|comment|details",
                lestart=started,
                ledir="newer",
                lelimit=100,
                **continuation,
            )
            for event in payload.get("query", {}).get("logevents", []):
                details = event.get("params", {})
                if (
                    marker in event.get("comment", "")
                    and normalize_wiki_username(event.get("user", "")) == actor
                    and PENDING_GROUP in details.get("oldgroups", [])
                    and PENDING_GROUP not in details.get("newgroups", [])
                ):
                    matches.append(event)
            if "continue" not in payload:
                break
            continuation = payload["continue"]
        else:
            return {"status": "uncertain", "reason": "rights_log_limit"}
        if len(matches) == 1 and PENDING_GROUP not in groups:
            return {
                "status": "confirmed",
                "log_id": matches[0].get("logid"),
                "username": canonical,
                "groups": list(groups),
            }
        return {
            "status": "external_change" if PENDING_GROUP not in groups else "uncertain",
            "matching_logs": len(matches),
            "groups": list(groups),
        }
