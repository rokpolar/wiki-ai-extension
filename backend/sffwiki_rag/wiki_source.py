"""Anonymous MediaWiki metadata reconciliation; never infer deletion from absence alone."""

import hashlib
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime

import requests

from sffwiki_rag.index import API


def positive(value):
    return type(value) is int and value > 0


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("source timestamp is missing")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("source timestamp has no timezone")
    return parsed.timestamp()


@dataclass(frozen=True)
class RecentChange:
    id: int
    observed_at: float
    pageid: int | None
    namespace: int | None
    needs_full: bool


def api_timestamp(seconds):
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class AnonymousAuth(requests.auth.AuthBase):
    def __call__(self, request):
        # Also suppress ambient .netrc authentication and preconfigured cookies.
        request.headers.pop("Authorization", None)
        request.headers.pop("Cookie", None)
        return request


class WikiSource:
    def __init__(self, endpoint=API, session=None):
        self.endpoint = endpoint
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "SFFWiki-RAG/0.1 anonymous-indexer"})
        self.calls = 0

    def request(self, **params):
        self.calls += 1
        response = self.session.get(
            self.endpoint,
            params={
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "maxlag": 5,
                "curtimestamp": 1,
                **params,
            },
            timeout=(3, 20),
            allow_redirects=False,
            auth=AnonymousAuth(),
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or "error" in data or "warnings" in data:
            raise ValueError("incomplete or rejected MediaWiki query")
        return data

    @staticmethod
    def metadata(page):
        if not positive(page.get("pageid")):
            raise ValueError("invalid canonical page identity")
        revisions = page.get("revisions", [])
        rev = revisions[0] if len(revisions) == 1 else {}
        public = (
            page.get("ns") == 0
            and "missing" not in page
            and "redirect" not in page
            and page.get("contentmodel", "wikitext") == "wikitext"
            and positive(rev.get("revid"))
            and page.get("lastrevid", rev.get("revid")) == rev.get("revid")
            and isinstance(page.get("title"), str)
            and bool(page["title"])
            and isinstance(rev.get("sha1"), str)
            and re.fullmatch(r"[a-f0-9]{40}", rev["sha1"]) is not None
            and "sha1hidden" not in rev
            and "texthidden" not in rev
        )
        return {
            "pageid": page["pageid"],
            "title": page.get("title", ""),
            "revision": rev.get("revid"),
            "sha1": rev.get("sha1"),
            "public": public,
        }

    def inventory(self):
        pages, continuation, seen = {}, {}, set()
        cutoff = None
        for _ in range(200):
            data = self.request(
                generator="allpages",
                gapnamespace=0,
                gapfilterredir="nonredirects",
                gaplimit=500,
                prop="info|revisions",
                rvprop="ids|timestamp|sha1",
                rvslots="main",
                **continuation,
            )
            cutoff = cutoff or timestamp(data["curtimestamp"])
            batch = data.get("query", {}).get("pages", [])
            if not isinstance(batch, list) or (not batch and "batchcomplete" not in data):
                raise ValueError("incomplete public inventory")
            for page in batch:
                meta = self.metadata(page)
                if meta["pageid"] in pages and pages[meta["pageid"]] != meta:
                    # Keep a repeated identity ambiguous through the rest of this poll.
                    meta["public"] = False
                pages[meta["pageid"]] = meta
            continuation = data.get("continue")
            if not continuation:
                return pages, cutoff
            key = tuple(sorted(continuation.items()))
            if key in seen:
                raise ValueError("inventory continuation cycle")
            seen.add(key)
        raise ValueError("inventory page limit exceeded")

    def recent_changes(self, start, end):
        """Read one fixed, completely paginated window of anonymous change hints."""
        if not 0 < start < end or int(start) >= int(end):
            raise ValueError("invalid recent changes window")
        changes, continuation, seen = {}, {}, set()
        for _ in range(16):
            data = self.request(
                list="recentchanges",
                rcstart=api_timestamp(start),
                rcend=api_timestamp(end),
                rcdir="newer",
                rclimit=500,
                rctype="edit|new|log",
                rcprop="ids|title|timestamp",
                **continuation,
            )
            if timestamp(data["curtimestamp"]) < end:
                raise ValueError("source clock precedes recent changes cutoff")
            query = data.get("query")
            batch = query.get("recentchanges") if isinstance(query, dict) else None
            if not isinstance(batch, list):
                raise ValueError("recent changes response missing")
            for item in batch:
                if not isinstance(item, dict):
                    raise ValueError("invalid recent changes entry")
                rcid = item.get("rcid")
                if not positive(rcid):
                    raise ValueError("recent changes identity missing")
                observed = timestamp(item["timestamp"])
                if not int(start) <= observed <= end:
                    raise ValueError("event lies outside requested window")
                pageid = item.get("pageid")
                namespace = item.get("ns")
                usable = positive(pageid) and type(namespace) is int and namespace >= 0
                change = RecentChange(
                    rcid, observed, pageid if positive(pageid) else None,
                    namespace if type(namespace) is int else None,
                    item.get("type") not in ("edit", "new") or not usable,
                )
                if rcid in changes and changes[rcid] != change:
                    raise ValueError("conflicting recent changes identity")
                changes[rcid] = change
            continuation = data.get("continue")
            if continuation is None:
                if "batchcomplete" not in data:
                    raise ValueError("recent changes response is incomplete")
                return list(changes.values())
            if not isinstance(continuation, dict) or set(continuation) != {"continue", "rccontinue"}:
                raise ValueError("unknown recent changes continuation")
            key = tuple(continuation[k] for k in ("continue", "rccontinue"))
            if not all(isinstance(value, str) for value in key) or key in seen:
                raise ValueError("invalid recent changes continuation")
            seen.add(key)
        raise ValueError("recent changes page limit exceeded")

    def pages(self, ids):
        result = {}
        for start in range(0, len(ids), 40):
            group = ids[start : start + 40]
            data = self.request(
                pageids="|".join(map(str, group)),
                prop="info|revisions",
                rvprop="ids|timestamp|sha1|content|contentmodel",
                rvslots="main",
            )
            batch = data.get("query", {}).get("pages", [])
            if not isinstance(batch, list):
                raise ValueError("canonical page response missing")
            found = set()
            for page in batch:
                pageid = page.get("pageid")
                if pageid not in group or pageid in found:
                    raise ValueError("canonical identity mismatch")
                found.add(pageid)
                meta = self.metadata(page)
                revisions = page.get("revisions", [])
                revision = revisions[0] if len(revisions) == 1 else {}
                slot = revision.get("slots", {}).get("main", {})
                hidden = any(
                    field in item
                    for field in ("texthidden", "sha1hidden", "suppressed")
                    for item in (revision, slot)
                )
                outside_scope = (
                    "missing" in page
                    or "redirect" in page
                    or ("ns" in page and page["ns"] != 0)
                    or page.get("contentmodel", "wikitext") != "wikitext"
                )
                if hidden or outside_scope:
                    result[pageid] = None
                    continue
                content = slot.get("content")
                if not meta["public"] or not isinstance(content, str):
                    raise ValueError("canonical visibility or content could not be verified")
                rev = revision
                if hashlib.sha1(content.encode()).hexdigest() != rev["sha1"]:
                    raise ValueError("canonical content hash mismatch")
                result[pageid] = {
                    "pageid": pageid,
                    "ns": 0,
                    "title": page["title"],
                    "revisions": [
                        {
                            "revid": rev["revid"],
                            "parentid": rev.get("parentid", 0),
                            "timestamp": rev.get("timestamp"),
                            "sha1": rev["sha1"],
                            "slots": {"main": {"content": content}},
                        }
                    ],
                }
            if found != set(group):
                raise ValueError("canonical response omitted page ids")
            time.sleep(0.05)
        return result

    def close(self):
        self.session.close()
