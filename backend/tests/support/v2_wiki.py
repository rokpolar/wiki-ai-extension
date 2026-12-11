"""A small in-memory MediaWiki Action API for the V2 write path.

It stands in for WikiApi, so the real revision reads, create_page and update_page run
against it. Like MediaWiki, an edit from the same account on a stale baserevid is merged
silently (no editconflict): the server-side revision check must refuse it first.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError

SESSION = SimpleNamespace(username="Alice", wiki_cookies={"session": "abc"})

CASE_TEMPLATEDATA = {
    "params": {
        name: {"label": name, "required": name == "이름"}
        for name in ("이름", "제조사", "사진", "부피", "출시일", "정규화 사양")
    }
}
# 잡템 has no photo field: the photo goes into the body as a thumbnail.
ACCESSORY_TEMPLATEDATA = {"params": {name: {"label": name} for name in ("이름", "제조사", "종류")}}


def _namespace(title: str) -> int:
    prefix = title.split(":", 1)[0] if ":" in title else ""
    return {"틀": 10, "Template": 10, "File": 6, "파일": 6, "사용자": 2}.get(prefix, 0)


class FakeMediaWiki:
    def __init__(self):
        self.pages: dict[str, dict] = {}
        self.posts: list[dict] = []
        self.files: set[str] = set()
        self.next_revid = 100
        self.next_pageid = 10
        self.hide_text: set[str] = set()
        # Raised instead of saving on the next edit.
        self.edit_error: Exception | None = None
        # Saved, then the response is lost on the next edit.
        self.lose_response = False
        self.index_titles: list[str] = []
        self.index_complete = True

    # Wiki state.

    def put(self, title: str, text: str, user: str = "Alice") -> int:
        page = self.pages.setdefault(
            title, {"pageid": self.next_pageid, "ns": _namespace(title), "revisions": []}
        )
        if not page["revisions"]:
            self.next_pageid += 1
        self.next_revid += 1
        page["revisions"].append({"revid": self.next_revid, "user": user, "content": text})
        return self.next_revid

    def text(self, title: str) -> str:
        return self.pages[title]["revisions"][-1]["content"]

    def latest(self, title: str) -> int:
        return self.pages[title]["revisions"][-1]["revid"]

    def edits(self) -> list[dict]:
        return [post for post in self.posts if post.get("action") == "edit"]

    # WikiApi surface.

    def api(self, **_kwargs):
        return _Client(self)

    def title_index(self):
        titles = list(dict.fromkeys([*self.pages, *self.index_titles]))
        return titles, self.index_complete, None if self.index_complete else "title_index_limit"

    def verify(self, filename: str) -> dict:
        name = filename.replace("_", " ").split(":", 1)[-1].strip()
        if name in self.files:
            return {"status": "verified", "filename": name, "width": 800, "height": 600}
        return {"status": "failed", "error_code": "verification_failed", "filename": name}


class _Client:
    def __init__(self, wiki: FakeMediaWiki):
        self.wiki = wiki

    def token(self, _kind):
        return "csrf"

    def get(self, **params):
        wiki = self.wiki
        if "revids" in params:
            wanted = int(params["revids"])
            title, revision = next(
                (t, r)
                for t, p in wiki.pages.items()
                for r in p["revisions"]
                if r["revid"] == wanted
            )
        else:
            title = params["titles"]
            if title not in wiki.pages:
                return {
                    "query": {"pages": [{"title": title, "missing": True, "ns": _namespace(title)}]}
                }
            revision = wiki.pages[title]["revisions"][-1]
        page = wiki.pages[title]
        slot = {"texthidden": True} if title in wiki.hide_text else {"content": revision["content"]}
        return {
            "query": {
                "pages": [
                    {
                        "pageid": page["pageid"],
                        "title": title,
                        "ns": page["ns"],
                        "fullurl": f"https://wiki.test/w/{title}",
                        "revisions": [
                            {
                                "revid": revision["revid"],
                                "timestamp": "2026-12-11T00:00:00Z",
                                "user": revision["user"],
                                "slots": {"main": slot},
                            }
                        ],
                    }
                ]
            }
        }

    def post(self, **params):
        wiki = self.wiki
        wiki.posts.append(params)
        if error := wiki.edit_error:
            wiki.edit_error = None
            raise error
        title = params["title"]
        exists = title in wiki.pages
        if params.get("createonly") and exists:
            raise WikiApiError("위키 API 오류 articleexists", code="articleexists")
        if params.get("nocreate") and not exists:
            raise WikiApiError("위키 API 오류 missingtitle", code="missingtitle")
        base = params.get("baserevid")
        if base is not None and base != wiki.latest(title):
            latest_user = wiki.pages[title]["revisions"][-1]["user"]
            if latest_user != params["assertuser"]:
                raise WikiApiError("위키 API 오류 editconflict", code="editconflict")
            # MediaWiki ignores a conflict with the same user's own newer revision.
        revid = wiki.put(title, params["text"], params["assertuser"])
        if wiki.lose_response:
            wiki.lose_response = False
            raise WikiUnavailableError("응답 유실")
        return {"edit": {"result": "Success", "title": title, "newrevid": revid}}


def install(monkeypatch) -> FakeMediaWiki:
    from app.integrations.mediawiki import revisions
    from app.wiki import pages

    wiki = FakeMediaWiki()
    monkeypatch.setattr(revisions, "WikiApi", wiki.api)
    monkeypatch.setattr(pages, "WikiApi", wiki.api)
    monkeypatch.setattr(pages, "verify_wiki_file", wiki.verify)
    monkeypatch.setattr(pages, "product_title_index", wiki.title_index)
    templates = {"Case": CASE_TEMPLATEDATA, "잡템": ACCESSORY_TEMPLATEDATA}
    monkeypatch.setattr(pages, "get_template_data", lambda name: templates.get(name))
    return wiki
