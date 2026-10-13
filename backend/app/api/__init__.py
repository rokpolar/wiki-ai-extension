"""HTTP 라우터 모음. API는 모두 /api 아래에 있고, 그 밖의 GET 경로는 SPA 화면이다."""

from app.api import admin, auth, documents, drafts, mcp_drafts, spa, system, wiki_chrome

ROUTERS = (
    system.router,
    auth.router,
    documents.router,
    drafts.router,
    mcp_drafts.router,
    admin.router,
    wiki_chrome.router,
    spa.router,
)

__all__ = ["ROUTERS"]
