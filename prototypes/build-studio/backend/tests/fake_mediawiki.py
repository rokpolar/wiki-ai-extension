"""An in-memory MediaWiki API with page ids, moves and redirects, for batch and single lookups."""

from urllib.parse import parse_qs, urlsplit

import httpx

from app.adapters.sffwiki_parser import _norm
from app.domain.wiki_titles import title_key


class FakeMediaWiki:
    def __init__(self, titles=(), *, seed=False, auto=False, missing=(), created=lambda: ()):
        self.pages = {}
        self.names = {}  # spelling variants the wiki normalizes, by _norm
        self.auto = auto  # every title that is not in ``missing`` exists
        self.missing = missing
        self.created = created
        self.next_id = 100
        self.down = False
        self.queries = []
        if seed:
            from app import sffwiki_adapter

            data = sffwiki_adapter.load_seed()
            for item in [*data["cases"], *data["parts"]]:
                if item.get("wikiTitle") and not item.get("isGeneric"):
                    self.add(item["wikiTitle"])
                    for name in (item["id"], item["name"], item["wikiTitle"], *item.get("wikiAliases", [])):
                        self.names.setdefault(_norm(name), item["wikiTitle"])
        for title in titles:
            self.add(title)

    # --- editing ------------------------------------------------------------------------------

    def add(self, title, *, ns=0, to=None, fragment=None):
        if title_key(title) not in self.pages:
            self.next_id += 1
            self.pages[title_key(title)] = dict(pageid=self.next_id, title=title, ns=ns, to=to, fragment=fragment)
        return self.pages[title_key(title)]["pageid"]

    def move(self, old, new, *, redirect=True):
        page = self.pages.pop(title_key(old))
        self.pages[title_key(new)] = {**page, "title": new}
        self.names = {name: title for name, title in self.names.items() if title != old}
        if redirect:
            self.add(old, to=new)

    def turn_into_redirect(self, title, to, fragment=None):
        self.pages[title_key(title)].update(to=to, fragment=fragment)

    def delete(self, title):
        del self.pages[title_key(title)]

    # --- API ----------------------------------------------------------------------------------

    def _find(self, title):
        for name in self.created():
            self.add(name)
        page = self.pages.get(title_key(title))
        if page is None and self.auto and title not in self.missing:
            self.add(title)
            page = self.pages[title_key(title)]
        return None if page and page["title"] in self.missing else page

    def _describe(self, page, props):
        out = {key: page[key] for key in ("pageid", "ns", "title")}
        if page["to"]:
            out["redirect"] = True
        if "redirects" in props:
            rows = [{key: row[key] for key in ("pageid", "ns", "title")}
                    | ({"fragment": row["fragment"]} if row["fragment"] else {})
                    for row in self.pages.values() if row["to"] and title_key(row["to"]) == title_key(page["title"])]
            if rows:
                out["redirects"] = rows
        return out

    def get(self, url):
        params = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        self.queries.append(params)
        if self.down:
            raise httpx.ConnectError("offline")
        if params["action"] == "opensearch":
            assert params["namespace"] == "0"
            return [params["search"], [], [], []]
        assert params["formatversion"] == "2"
        props = params["prop"].split("|")
        if "pageids" in params:
            by_id = {page["pageid"]: page for page in self.pages.values()}
            return {"query": {"pages": [
                self._describe(by_id[value], props) if value in by_id else {"pageid": value, "missing": True}
                for value in map(int, params["pageids"].split("|"))]}}
        titles = params["titles"].split("|")
        assert len(titles) <= 50 and len(url) < 8000
        normalized, redirects, pages = [], [], {}
        for title in titles:
            page = self._find(title)
            if page is None and (name := self.names.get(_norm(title))) and name != title:
                normalized.append({"from": title, "to": name})
                title, page = name, self._find(name)
            seen = set()
            while page and page["to"] and params.get("redirects"):
                redirects.append({"from": page["title"], "to": page["to"],
                                  **({"tofragment": page["fragment"]} if page["fragment"] else {})})
                if page["title"] in seen:
                    page = False
                    break
                seen.add(page["title"])
                title, page = page["to"], self._find(page["to"])
            if page is not False:
                pages[title_key(title)] = self._describe(page, props) if page else {
                    "ns": 0, "title": title, "missing": True}
        return {"query": {"normalized": normalized, "redirects": redirects, "pages": list(pages.values())}}
