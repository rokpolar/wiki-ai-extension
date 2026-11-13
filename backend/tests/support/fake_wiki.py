"""Offline MediaWiki doubles with explicit captured dependencies.

Factories preserve each existing transport, conflict and recovery behavior. Test-local
mutable state is supplied explicitly rather than shared between unrelated scenarios.
"""

from __future__ import annotations


def make_api_auth_fakewikiapi():
    class FakeWikiApi:
        """WikiApi 대역 — userinfo 응답이나 예외를 미리 정해 둔다."""

        responses: list = []
        calls: list = []

        def __init__(self, *, cookies=None, **_kwargs):
            self._cookies = dict(cookies or {})

        def userinfo(self, *props):
            FakeWikiApi.calls.append(props)
            result = FakeWikiApi.responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        def cookies(self):
            return {**self._cookies, "refreshed": "1"}

    return FakeWikiApi


def make_audit_wiki_audit_api(WikiUnavailableError, zlib):
    class Api:
        """Serves `pages` keyed by title; `spill` moves categories into a continued response."""

        def __init__(self, wiki_pages, *, spill=False, broken=False):
            self.pages, self.spill, self.broken = wiki_pages, spill, broken
            self.calls = []

        def __call__(self, **kwargs):
            return self

        def get(self, **params):
            self.calls.append(params)
            return {
                "query": {
                    "allpages": [
                        {"title": title} for title in sorted(self.pages) if ":" not in title
                    ]
                }
            }

        def post(self, **params):
            self.calls.append(params)
            if self.broken:
                raise WikiUnavailableError("down")
            titles = params["titles"].split("|")
            if titles[0].startswith("File:"):
                return {"query": {"pages": [self._file(t) for t in titles]}}
            spilled = self.spill and "clcontinue" not in params
            rows = [self._page(t, not spilled) for t in titles]
            payload = {"query": {"pages": rows}}
            if spilled:
                payload["continue"] = {"clcontinue": "x", "continue": "||"}
            return payload

        def _file(self, title):
            name = title.split(":", 1)[1]
            page = self.pages.get(title)
            if page is None:
                return {"title": title, "missing": True}
            return {
                "title": title,
                "imageinfo": [{"size": 10, "mime": "image/jpeg", "sha1": "abc"}],
                "revisions": [{"slots": {"main": {"content": page}}}],
                "name": name,
            }

        def _page(self, title, categories=True):
            page = self.pages.get(title)
            if page is None:
                return {"title": title, "missing": True}
            row = {
                "title": title,
                "pageid": zlib.crc32(title.encode()) % 10000,
                "revisions": [
                    {
                        "revid": 7,
                        "timestamp": "2026-11-05T00:00:00Z",
                        "user": "Bot",
                        "slots": {"main": {"content": page["text"]}},
                    }
                ],
                "extlinks": [{"url": url} for url in page.get("links", ["https://acme.test/a"])],
            }
            if categories:
                row["categories"] = [{"title": c} for c in page.get("categories", ["분류:PSU"])]
            return row

    return Api


def make_drafts_list_batches_wiki_titles_and_filters_category(base, calls):
    class Api:
        def __init__(self, **kw):
            pass

        def get(self, **kw):
            assert "rvlimit" not in kw, "MediaWiki forbids rvlimit on multi-title queries"
            calls.append(kw)
            return {"query": {"pages": [{"title": base["page_title"], "missing": True}]}}

    return Api


def make_drafts_history_recovery_identifies_original_revision_after_later_edit(
    draft, later, original
):
    class HistoryApi:
        def __init__(self, **kw):
            pass

        def get(self, **kw):
            return {
                "query": {
                    "pages": [
                        {"pageid": 1, "title": draft["page_title"], "revisions": [original, later]}
                    ]
                }
            }

    return HistoryApi


def make_drafts_render_uses_authenticated_parse_post_and_wiki_styles(calls):
    class Api:
        def __init__(self, *, cookies):
            assert cookies == {"wiki": "session"}

        def post(self, **params):
            calls.append(params)
            return {
                "parse": {
                    "text": '<div class="mw-parser-output"><img src="/images/part.png" srcset="/images/part.png 1x, /images/part2.png 2x"><a href="#cite_note-1">[1]</a><a href="/w/index.php?title=Case">Case</a><script>alert(1)</script><img src="javascript:bad" onerror="bad()"><iframe src="/private"></iframe></div>',
                    "headhtml": '<!doctype html><html><head><link rel="stylesheet" href="/w/load.php?modules=site.styles"><link rel="stylesheet" href="https://evil.test/style.css"><script>private_config()</script></head><body class="skin-vector skin-vector-2022">',
                    "categorieshtml": '<div id="catlinks">케이스</div>',
                }
            }

    return Api


def make_integrations_page_deletions_fakeapi(deepcopy):
    class FakeApi:
        def __init__(self):
            self.user = {"id": 3, "name": "alice", "rights": ["read", "delete"]}
            self.source = {
                "title": "삭제 검토 문서",
                "ns": 0,
                "pageid": 10,
                "revisions": [{"revid": 70, "slots": {"main": {"content": "기존 본문·출처"}}}],
            }
            self.after = {"title": "삭제 검토 문서", "ns": 0, "missing": True}
            self.by_id = {"pageid": 10, "missing": True}
            self.response = {"delete": {"title": "삭제 검토 문서", "logid": 123}}
            self.error = None
            self.verify_error = None
            self.incomplete = False
            self.posts, self.gets, self.tokens = [], [], []

        def userinfo(self, *props):
            assert props == ("rights",)
            return self.user

        def token(self, kind):
            self.tokens.append(kind)
            return "fake-csrf"

        def get(self, **params):
            self.gets.append(params)
            assert params["action"] == "query" and "redirects" not in params
            if self.posts and self.verify_error:
                raise self.verify_error
            if self.incomplete:
                return {"query": {"pages": []}}
            if "pageids" in params:
                assert params["pageids"] == 10
                page = self.by_id
            else:
                assert params["titles"] in {"삭제 검토 문서", "삭제_검토_문서"}
                page = self.after if self.posts else self.source
            return {"query": {"pages": [deepcopy(page)]}}

        def post(self, **params):
            self.posts.append(params)
            if self.error:
                raise self.error
            return self.response

    return FakeApi


def make_integrations_page_moves_fakeapi(article, deepcopy):
    class FakeApi:
        def __init__(self):
            self.user = {"id": 3, "name": "alice", "rights": ["read", "edit", "move"]}
            self.source = article()
            self.destination = {"title": "새 제품", "ns": 0, "missing": True}
            self.after = article("새 제품", revision=71)
            self.redirect = {**article(page_id=11, revision=72), "redirect": True}
            self.resolved_id = 10
            self.resolved_to = "새 제품"
            self.posts = []
            self.gets = []
            self.tokens = []
            self.error = None
            self.verify_error = None
            self.response = {"move": {"from": "기존 제품", "to": "새 제품"}}

        def userinfo(self, *props):
            assert props == ("rights",)
            return self.user

        def token(self, kind):
            self.tokens.append(kind)
            return "fake-csrf"

        def get(self, **params):
            self.gets.append(params)
            assert params["action"] == "query"
            assert params["titles"] in {"기존 제품", "새 제품", "기존_제품", "새_제품"}
            if self.posts and self.verify_error:
                raise self.verify_error
            if params.get("redirects"):
                return {
                    "query": {
                        "pages": [{"pageid": self.resolved_id}],
                        "redirects": [{"from": "기존 제품", "to": self.resolved_to}],
                    }
                }
            source = params["titles"].replace("_", " ") == "기존 제품"
            page = (
                (self.redirect if source else self.after)
                if self.posts
                else (self.source if source else self.destination)
            )
            return {"query": {"pages": [deepcopy(page)]}}

        def post(self, **params):
            self.posts.append(params)
            if self.error:
                raise self.error
            return self.response

    return FakeApi


def make_mcp_server_expired_session_is_renewed_and_shared_after_token_refresh_and_provider_restart(
    generation,
):
    class Wiki:
        def __init__(self, *, cookies, **kwargs):
            self.current = dict(cookies)

        def userinfo(self, *props):
            # The old short-lived session is gone; MediaWiki's remember cookie restores it.
            if self.current.get("UserToken") != "remembered":
                return {"id": 0, "anon": True}
            generation[0] += 1
            self.current["session"] = f"renewed-{generation[0]}"
            return {"id": 1, "name": "alice", "groups": ["*", "user"]}

        def cookies(self):
            return self.current

    return Wiki


def make_mcp_server_profile_uses_stable_account_id_and_official_connection_schema(info):
    class Wiki:
        def __init__(self, **kwargs):
            pass

        def userinfo(self):
            return info

    return Wiki


def make_mcp_server_connection_aliases_do_not_change_authoritative_account_id(info):
    class Api:
        def __init__(self, **kwargs):
            pass

        def userinfo(self):
            return info

    return Api


def make_ops_view_edit_and_revision_urls_preserve_titles(official_url, title):
    class Api:
        def __init__(self, **kwargs):
            pass

        def get(self, **kwargs):
            assert kwargs["prop"] == "revisions|info" and kwargs["inprop"] == "url"
            return {
                "query": {
                    "pages": [
                        {
                            "pageid": 153,
                            "title": title,
                            "fullurl": official_url,
                            "revisions": [{"revid": 279, "slots": {"main": {"content": "body"}}}],
                        }
                    ]
                }
            }

    return Api


def make_products_infobox_inventory_fakeapi():
    class FakeAPI:
        def __init__(self, definitions, pages):
            self.definitions = definitions
            self.pages = pages
            self.calls = []

        def transclusions(self, template):
            return iter(self.definitions.get(template, []))

        def fetch_pages(self, titles):
            self.calls.append(list(titles))
            return {title: self.pages[title] for title in titles if title in self.pages}

    return FakeAPI


def make_products_title_index_paginates_and_caches_complete_lookup():
    class Site:
        def __init__(self):
            self.calls = []

        def get(self, *args, **kwargs):
            self.calls.append(kwargs)
            if "apcontinue" not in kwargs:
                return {
                    "query": {"allpages": [{"title": "First"}]},
                    "continue": {"apcontinue": "Next", "continue": "-||"},
                }
            return {"query": {"allpages": [{"title": "Fractal Design Terra"}]}}

    return Site


def make_products_partial_search_retains_candidates_from_successful_pages():
    class Site:
        def get(self, *args, **kwargs):
            if "sroffset" in kwargs:
                raise TimeoutError("search page timed out")
            return {
                "query": {"search": [{"title": "Fractal Design Terra"}]},
                "continue": {"sroffset": 50, "continue": "-||"},
            }

    return Site


def make_products_capped_title_index_shares_one_refresh_between_threads(entered, release):
    class Site:
        calls = 0

        def get(self, *args, **kwargs):
            self.calls += 1
            entered.set()
            assert release.wait(5)
            offset = kwargs.get("apcontinue", 0)
            return {
                "query": {
                    "allpages": [{"title": f"Product {i}"} for i in range(offset, offset + 500)]
                },
                "continue": {"apcontinue": offset + 500},
            }

    return Site


def make_registration_registration_stubapi():
    class StubApi:
        def __init__(self, removed):
            self.removed = removed
            self.did_remove = False

        def token(self, token_type):
            assert token_type in {"login", "userrights"}
            return token_type + "-token"

        def get(self, **params):
            if params.get("list") == "users":
                groups = ["*", "user"] if self.did_remove else ["*", "user", "pending"]
                return {"query": {"users": [{"name": "TestUser", "groups": groups}]}}
            raise AssertionError(params)

        def post(self, **params):
            if params.get("action") == "login":
                assert params["lgtoken"] == "login-token"
                return {"login": {"result": "Success"}}
            if params.get("action") == "userrights":
                assert params["token"] == "userrights-token"
                self.did_remove = bool(self.removed)
                return {"userrights": {"removed": self.removed}}
            raise AssertionError(params)

    return StubApi


def make_registration_approval_env():
    class FakeWikiClient:
        removed: list = []

        def user_groups(self, username):
            return username, ("*", "user", "pending")

        def list_pending_users(self):
            return ["TestUser"]

        def remove_pending(self, username, *, reason):
            from app.registration.wiki_approval import ApprovalResult

            FakeWikiClient.removed.append(username)
            return ApprovalResult(username, ("pending",), ("*", "user"))

    return FakeWikiClient


def make_support_image_upload_e2e_mockwiki(
    Image,
    PageSnapshot,
    TEXT,
    WikiApiError,
    WikiUnavailableError,
    hashlib,
    io,
    photo_photo_field,
    png,
):
    class MockWiki:
        def __init__(self):
            self.files = {}
            self.upload_count = 0
            self.revision = 7
            self.text = TEXT
            self.write_count = 0
            self.mode = ""
            self.after_upload = None
            self.description_writes = 0

        def upload(self, stream, *, filename, description="", **kwargs):
            self.upload_count += 1
            if self.mode == "timeout_before_write":
                self.mode = ""
                raise TimeoutError("request never reached MediaWiki")
            if self.mode == "wiki_unavailable":
                self.mode = ""
                raise WikiUnavailableError("wiki maintenance")
            self.files[filename] = {
                "content": stream.read(),
                "description": description if self.mode != "provenance_failure" else "",
            }
            if self.after_upload:
                self.after_upload()
            if self.mode == "lost_response":
                self.mode = ""
                raise TimeoutError("remote upload saved but response lost")
            if self.mode == "wrong_bytes":
                out = io.BytesIO()
                Image.new("RGB", (640, 480), "blue").save(out, format="PNG")
                self.files[filename]["content"] = out.getvalue()
            return {"result": "Success", "filename": filename}

        def file_snapshot(self, title, **kwargs):
            name = title.removeprefix("File:")
            row = self.files.get(name)
            return PageSnapshot(
                title,
                bool(row),
                1,
                "t",
                row["description"] if row else "",
                "https://wiki.test/" + title,
            )

        def file_write(self, title, text, **kwargs):
            if self.mode == "provenance_failure":
                raise WikiApiError("description failed", code="editconflict")
            self.description_writes += 1
            self.files[title.removeprefix("File:")]["description"] = text
            return PageSnapshot(title, True, 2, "t", text, "https://wiki.test/" + title)

        def lookup(self, name):
            row = self.files.get(name)
            if row is None:
                return {"observed_file_status": "missing", "filename": name, "transient": False}
            return {
                "observed_file_status": "verified",
                "filename": name,
                "sha256": hashlib.sha256(row["content"]).hexdigest(),
                "url": "https://wiki.test/files/" + name,
                "transient": False,
            }

        def info(self, name):
            row = self.files.get(name)
            if not row:
                return {"status": "failed", "error_code": "missing"}
            with Image.open(io.BytesIO(row["content"])) as image:
                width, height = image.size
            return {
                "status": "verified",
                "error_code": None,
                "filename": name,
                "mime": "image/png",
                "width": width,
                "height": height,
            }

        def writer(self, title, text, revision):
            self.write_count += 1
            if self.mode == "article_failure":
                self.mode = ""
                raise ConnectionError("article save failed")
            if self.mode == "other_photo":
                self.mode = ""
                self.files["Human.png"] = {"content": png(700, 500), "description": "Human"}
                self.text = TEXT.replace("|사진=", "|사진=Human.png")
                self.revision += 1
                raise WikiApiError("other user edited", code="editconflict")
            if revision != self.revision:
                raise WikiApiError("revision conflict", code="editconflict")
            assert photo_photo_field.same_non_photo(self.text, text)
            self.text = text
            self.revision += 1
            return {"revision_id": self.revision, "wikitext": self.text, "page_title": title}

    return MockWiki


def make_support_photo_acquisition_wiki(PageSnapshot):
    class Wiki:
        def __init__(self):
            self.pages, self.writes = {}, []

        def snapshot(self, title, **kwargs):
            return self.pages.get(
                title, PageSnapshot(title, False, None, None, "", f"https://wiki.test/{title}")
            )

        def create(self, title, text, **kwargs):
            return self.write(title, text)

        def update(self, title, text, *, base_revision_id, **kwargs):
            if self.snapshot(title).revision_id != base_revision_id:
                raise RuntimeError("conflict")
            return self.write(title, text)

        def write(self, title, text, **kwargs):
            revision = len(self.writes) + 101
            page = PageSnapshot(
                title, True, revision, "t", text, f"https://wiki.test/{title}", 42, 0
            )
            self.pages[title] = page
            self.writes.append(text)
            return page

    return Wiki


def make_support_plugin_fakewikiapi():
    class _FakeWikiApi:
        """mediawiki.revisions가 쓰는 WikiApi 대역 — 편집 요청 파라미터를 기록한다."""

        edits: list[dict] = []
        revision = 7
        exists = True
        error = None

        def __init__(self, **_kwargs):
            pass

        def token(self, _kind):
            return "csrf"

        def get(self, **_params):
            if not type(self).exists:
                return {"query": {"pages": [{"missing": True}]}}
            return {
                "query": {
                    "pages": [
                        {
                            "pageid": 1,
                            "title": "문서",
                            "revisions": [
                                {
                                    "revid": _params.get("revids", type(self).revision),
                                    "slots": {"main": {"content": "기존"}},
                                }
                            ],
                        }
                    ]
                }
            }

        def post(self, **params):
            if type(self).error:
                raise type(self).error
            type(self).edits.append(params)
            return {"edit": {"result": "Success", "title": "문서", "newrevid": 11}}

    return _FakeWikiApi


def make_support_plugin_images_fakeapi():
    class _FakeApi:
        def __init__(self, payload):
            self.payload = payload

        def __call__(self, **kw):
            return self

        def get(self, **params):
            return self.payload

    return _FakeApi


def make_support_policy_drafts_wiki(PageSnapshot):
    class _Wiki:
        def __init__(self, page: PageSnapshot):
            self.page = page
            self.saved: list[str] = []
            self.fail_after_save = False

        def snapshot(self, title, **kw):
            return self.page

        def create(self, title, wikitext, **kw):
            self.saved.append(wikitext)
            self.page = PageSnapshot(title, True, 11, "t", wikitext, "https://wiki.test/x")
            if self.fail_after_save:
                raise ConnectionError("response lost")
            return self.page

    return _Wiki


def make_support_web_documents_wiki(PRINCIPAL, PageSnapshot, WikiApiError):
    class Wiki:
        def __init__(self):
            self.pages, self.writes, self.revisions = {}, [], []
            self.fail_after_write = False

        def snapshot(self, title, **kwargs):
            return self.pages.get(
                title,
                PageSnapshot(title, False, None, None, "", f"https://wiki.test/index.php/{title}"),
            )

        def create(self, title, text, **kwargs):
            if title in self.pages:
                raise WikiApiError("exists", code="articleexists")
            return self.write(title, text, 0, **kwargs)

        def update(self, title, text, *, base_revision_id, **kwargs):
            if self.snapshot(title).revision_id != base_revision_id:
                raise WikiApiError("changed", code="editconflict")
            return self.write(title, text, base_revision_id, **kwargs)

        def write(self, title, text, parent, **kwargs):
            revision = len(self.revisions) + 101
            page = PageSnapshot(
                title, True, revision, "t", text, f"https://wiki.test/index.php/{title}", 42, 0
            )
            self.pages[title] = page
            self.writes.append(dict(title=title, text=text, **kwargs))
            self.revisions.append(
                dict(
                    revid=revision,
                    parentid=parent,
                    userid=PRINCIPAL.user_id,
                    comment=kwargs["summary"],
                    slots={"main": {"content": text}},
                )
            )
            if self.fail_after_write:
                raise TimeoutError("response lost")
            return page

        def get(self, **kwargs):
            title = kwargs["titles"]
            if not self.revisions:
                # MediaWiki reports a page that was never saved as missing, not as empty.
                return {"query": {"pages": [{"title": title, "ns": 0, "missing": True}]}}
            return {
                "query": {
                    "pages": [{"title": title, "pageid": 42, "ns": 0, "revisions": self.revisions}]
                }
            }

    return Wiki
