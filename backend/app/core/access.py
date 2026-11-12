"""Wiki group and configured administrator predicates."""

from app.core.config import settings

PENDING_GROUP = "pending"

MEMBER_GROUP = "user"

ADMIN_GROUPS = frozenset({"sysop", "bureaucrat"})


def is_approved(groups: list[str]) -> bool:
    """Allow AI Extension access only to logged-in users who are not pending."""
    return PENDING_GROUP not in groups and MEMBER_GROUP in groups


def is_admin(username: str | None, groups: list[str]) -> bool:
    if not username or PENDING_GROUP in groups:
        return False
    return username in settings.admin_usernames or any(g in ADMIN_GROUPS for g in groups)
