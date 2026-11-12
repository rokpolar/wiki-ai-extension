"""HTTP routers: APIs live below /api; other GET paths serve the SPA."""

from app.api import admin, auth, mcp_drafts, spa, system, wiki_chrome

ROUTERS = (
    system.router,
    auth.router,
    mcp_drafts.router,
    admin.router,
    wiki_chrome.router,
    spa.router,
)

__all__ = ["ROUTERS"]
