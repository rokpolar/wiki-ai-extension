"""Wiki group and configured administrator predicates."""

from app.core.config import settings

PENDING_GROUP = "pending"

MEMBER_GROUP = "user"

ADMIN_GROUPS = frozenset({"sysop", "bureaucrat"})


def is_approved(groups: list[str]) -> bool:
    """AI Extension 사용 승인 여부 — 로그인 사용자이고 pending이 아니어야 한다."""
    return PENDING_GROUP not in groups and MEMBER_GROUP in groups


def is_admin(username: str | None, groups: list[str]) -> bool:
    if not username or PENDING_GROUP in groups:
        return False
    return username in settings.admin_usernames or any(g in ADMIN_GROUPS for g in groups)
