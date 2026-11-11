"""Create private test drafts through the internal saving service."""

from app.drafts import saving as draft_saving
from app.mcp_server import context as tools


def save_private_draft(**kwargs):
    session = tools._session(tools.WRITE_SCOPE)
    return draft_saving.save_draft(tools._draft_principal(session), session.wiki_cookies, **kwargs)
