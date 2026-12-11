"""Review subpages are written by people only; the AI may read them but never write them."""

import asyncio

import pytest

from app.core.titles import has_review_list, is_review_title
from app.documents import pipeline
from app.integrations.mediawiki import deletions, moves, revisions
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server.tools import direct as direct_tools
from app.products import search
from app.products.projection import public_product_document
from app.publication import engine as publication_engine
from tests.support.legacy_mcp import mcp
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.web_documents import BODY, PRINCIPAL, USER_DATA

REVIEW = "Fractal Design Node 202/후기/rokpolar 1"
PRODUCT = "Fractal Design Node 202"
WIKI = dict(wiki_cookies={"session": "abc"}, wiki_username="alice")


@pytest.mark.parametrize(
    "title",
    [
        "X/후기",
        "X/후기/a",
        "X/후기/a/b",
        "X_Y/후기/rokpolar_1",
        "ASRock Z790 PG-ITX/TB4/후기/a",
        REVIEW,
    ],
)
def test_review_titles(title):
    assert is_review_title(title)
    assert not public_product_document(title, "{{Case|이름=X}}")


@pytest.mark.parametrize("title", ["X/TB4", "후기", "후기/a", "X/후기록", "X/사용 후기", PRODUCT])
def test_titles_that_are_not_reviews(title):
    assert not is_review_title(title)
    # The inline copy in public_product_document must agree with is_review_title.
    assert public_product_document(title, "{{Case|이름=X}}")


def test_review_rule_is_main_namespace_only():
    assert not is_review_title(REVIEW, namespace=2)
    assert not is_review_title(REVIEW, namespace=None)


# ─── not products ──────────────────────────────────────────────────────────


def test_title_index_drops_reviews(monkeypatch):
    class Site:
        def get(self, *args, **kwargs):
            pages = [PRODUCT, REVIEW, f"{PRODUCT}/후기", "ASRock Z790 PG-ITX/TB4"]
            return {"query": {"allpages": [{"title": title} for title in pages]}}

    assert search._read_title_index(Site()) == (
        [PRODUCT, "ASRock Z790 PG-ITX/TB4"],
        True,
        None,
    )


def test_reviews_count_toward_the_title_scan_limit(monkeypatch):
    class Site:
        calls = 0

        def get(self, *args, **kwargs):
            self.calls += 1
            pages = [{"title": f"{PRODUCT}/후기/{self.calls}-{i}"} for i in range(500)]
            return {"query": {"allpages": pages}, "continue": {"apcontinue": str(self.calls)}}

    site = Site()
    assert search._read_title_index(site) == ([], False, "title_index_limit")
    assert site.calls == search._INDEX_LIMIT // 500


def test_product_matching_never_returns_a_review(monkeypatch):
    # A wiki search can still return a review subpage; matching drops it before any body read.
    monkeypatch.setattr(search, "product_title_index", lambda: ([PRODUCT], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda q: ([REVIEW, PRODUCT], True))
    read = []

    def bodies(titles):
        read.extend(titles)
        body = "{{Case|이름=" + PRODUCT + "|제조사=Fractal Design}}"
        return {title: body if title in {PRODUCT, REVIEW} else None for title in titles}

    monkeypatch.setattr(search, "get_pages_wikitext", bodies)
    result = search.find_product_pages(product_name="Node 202", manufacturer="Fractal Design")
    assert result["exact_match"]["page_title"] == PRODUCT
    titles = [row["page_title"] for row in result["probable_matches"]]
    assert REVIEW not in titles and REVIEW not in read
    assert REVIEW in result["excluded_example_titles"]


def test_get_wiki_page_reads_a_review_without_product_data(monkeypatch):
    from app.mcp_server.tools import wiki_read

    _stub_tool_auth(monkeypatch)
    text = "{{후기|제품=Fractal Design Node 202|이름=Fractal Design Node 202}}\n조용하다."
    snapshot = PageSnapshot(REVIEW, True, 17, "t", text, "u", 3, 0)
    monkeypatch.setattr(wiki_read, "get_page_snapshot", lambda *a, **kw: snapshot)
    monkeypatch.setattr(wiki_read, "read", lambda *a: pytest.fail("no product data"))
    result = tool_definition(mcp, "get_wiki_page").fn(REVIEW, include_product=True, category="case")
    assert result["wikitext"] == text and result["revision_id"] == 17
    assert result["product_error"] == "review_page_human_only" and "product" not in result


# ─── one write-time guard ──────────────────────────────────────────────────


@pytest.fixture
def no_wiki(monkeypatch):
    def connect(**kwargs):
        pytest.fail("a review write must be refused before any wiki call")

    for module in (revisions, moves, deletions):
        monkeypatch.setattr(module, "WikiApi", connect)


def _refused(call):
    with pytest.raises(ReviewPageError) as caught:
        call()
    assert caught.value.code == "review_page_human_only" and not caught.value.transient


def test_create_and_update_refuse_reviews(no_wiki):
    _refused(lambda: revisions.create_page(REVIEW, "본문", summary="s", **WIKI))
    _refused(lambda: revisions._edit(REVIEW.replace(" ", "_"), failure="x", text="본문", **WIKI))


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("source,target", [(REVIEW, f"{PRODUCT}/후기/b"), (PRODUCT, REVIEW)])
def test_move_refuses_review_source_or_target(no_wiki, source, target, dry_run):
    _refused(
        lambda: moves.move_page(
            source,
            target,
            expected_page_id=10,
            base_revision_id=70,
            reason="r",
            dry_run=dry_run,
            **WIKI,
        )
    )


class ReviewDeleteApi:
    """The review page REVIEW (id 10, revision 70) created by `creator`, showing `files`.

    files maps a file title to a dict: id, uploaders (every version), used_by and linked_by
    (page ids), redirect, more (a continued response), broken (lookup error). Deleting the
    review removes its own file links, as MediaWiki does.
    """

    def __init__(self, creator, files=None, jobs=0, image_pages=1):
        self.creator = creator
        self.files = {name: dict(spec) for name, spec in (files or {}).items()}
        self.jobs = jobs
        self.image_pages = image_pages
        self.posts = []
        self.file_reads = 0
        self.post_error = None
        self.post_response = None

    def userinfo(self, *props):
        return {"id": 3, "name": "alice", "rights": ["read", "delete"]}

    def token(self, kind):
        return "csrf"

    def _review_gone(self):
        return any(post["pageid"] == 10 for post in self.posts)

    def _images(self, params):
        names = [] if self._review_gone() else list(self.files)
        page_no = int(params.get("imcontinue", 0))
        chunk = names[page_no :: self.image_pages]
        payload = {"query": {"pages": [{"pageid": 10, "images": [{"title": n} for n in chunk]}]}}
        if page_no + 1 < self.image_pages:
            payload["continue"] = {"imcontinue": str(page_no + 1), "continue": "||"}
        return payload

    def _file(self, name):
        self.file_reads += 1
        spec = self.files.get(name)
        if spec is None:
            return {"query": {"pages": [{"title": name, "ns": 6, "missing": True}]}}
        if spec.get("broken"):
            raise WikiApiError("timeout", code="http_timeout", transient=True)
        gone = self._review_gone()

        def uses(ids):
            return [{"pageid": i, "title": f"page {i}"} for i in ids if not (i == 10 and gone)]

        page = {
            "title": name,
            "ns": 6,
            "pageid": spec["id"],
            "imagerepository": "local",
            "imageinfo": [
                {"user": "alice", "userhidden": True} if u == "hidden-alice" else {"user": u}
                for u in spec["uploaders"]
            ],
            "fileusage": uses(spec.get("used_by", [10])),
            "linkshere": uses(spec.get("linked_by", [])),
        }
        if spec.get("redirect"):
            page["redirect"] = True
        payload = {"query": {"pages": [page]}}
        if spec.get("more"):
            payload["continue"] = {"iistart": "x", "continue": "||"}
        return payload

    def get(self, **params):
        if params.get("meta") == "siteinfo":
            return {"query": {"statistics": {"jobs": self.jobs}}}
        if params.get("rvdir") == "newer":
            if self.creator == "hidden-alice":
                revision = {"user": "alice", "userhidden": True}
            else:
                revision = {} if self.creator is None else {"user": self.creator}
            return {"query": {"pages": [{"pageid": 10, "revisions": [revision]}]}}
        if params.get("prop") == "images":
            return self._images(params)
        if str(params.get("titles", "")).startswith("파일:"):
            return self._file(params["titles"])
        if self._review_gone():
            return {"query": {"pages": [{"title": REVIEW, "ns": 0, "pageid": 10, "missing": True}]}}
        page = {
            "title": str(params.get("titles", REVIEW)).replace("_", " "),
            "ns": 0,
            "pageid": 10,
            "revisions": [{"revid": 70, "slots": {"main": {"content": "후기"}}}],
        }
        return {"query": {"pages": [page]}}

    def post(self, **params):
        self.posts.append(params)
        if params["pageid"] == 10:
            return {"delete": {"title": REVIEW, "logid": 9}}
        if self.post_error:
            raise self.post_error
        if self.post_response is not None:
            return self.post_response
        for name, spec in list(self.files.items()):
            if spec["id"] == params["pageid"]:
                del self.files[name]
                return {"delete": {"title": name, "logid": 100 + spec["id"]}}
        raise AssertionError(params)


def _delete_review(monkeypatch, creator, dry_run, files=None, ids=None, title=None, **fake):
    api = ReviewDeleteApi(creator, files, **fake)
    monkeypatch.setattr(deletions, "WikiApi", lambda **kwargs: api)
    call = lambda: deletions.delete_page(  # noqa: E731
        (title or REVIEW).replace(" ", "_"),
        expected_page_id=10,
        base_revision_id=70,
        reason="작성자 요청",
        dry_run=dry_run,
        delete_file_ids=ids,
        **WIKI,
    )
    return api, call


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("creator", ["bob", None, "hidden-alice"])
def test_delete_refuses_a_review_someone_else_created(monkeypatch, creator, dry_run):
    # A missing or suppressed first-revision user counts as someone else, even when the
    # suppressed name is shown to a privileged caller.
    api, call = _delete_review(monkeypatch, creator, dry_run)
    with pytest.raises(ReviewPageError) as caught:
        call()
    assert caught.value.code == "review_page_not_own" and not api.posts


def test_delete_allows_the_creator_to_delete_their_own_review(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=True)
    assert call()["status"] == "ready" and not api.posts
    api, call = _delete_review(monkeypatch, "alice", dry_run=False)
    result = call()
    assert result["deleted"] and result["verified"] and api.posts[0]["pageid"] == 10


def test_delete_tool_reports_refusals_instead_of_a_bare_error(monkeypatch):
    _stub_tool_auth(monkeypatch)
    api, _ = _delete_review(monkeypatch, "bob", dry_run=True)
    result = asyncio.run(
        tool_definition(mcp, "delete_wiki_page").fn(
            page_title=REVIEW, expected_page_id=10, base_revision_id=70, reason="r"
        )
    )
    assert result["ok"] is False and result["error_code"] == "review_page_not_own"
    assert "연결한 계정이 처음 만든" in result["message"] and not api.posts


def test_move_tool_reports_the_review_refusal_as_data(monkeypatch, no_wiki):
    _stub_tool_auth(monkeypatch)
    result = asyncio.run(
        tool_definition(mcp, "move_wiki_page").fn(
            page_title=REVIEW,
            new_title=f"{PRODUCT}/후기/b",
            expected_page_id=10,
            base_revision_id=70,
            reason="r",
        )
    )
    assert result["ok"] is False and result["error_code"] == "review_page_human_only"


def test_existing_preparation_is_still_refused_at_write_time(wiki, monkeypatch):
    # Prepare and validate add no review check; the final wiki write refuses it.
    monkeypatch.setattr(publication_engine, "create_page", revisions.create_page)
    monkeypatch.setattr(pipeline, "_reconcile", lambda *a: None)
    prepared = pipeline.prepare(PRINCIPAL, {}, REVIEW, "r", "publish")
    validated = pipeline.validate(
        PRINCIPAL, {}, "", BODY, preparation_id=prepared["preparation_id"], sources=USER_DATA
    )
    assert validated["ready"]
    result = asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            prepared["preparation_id"],
            "publish",
            "k1",
            BODY,
            validated["candidate_hash"],
            sources=USER_DATA,
        )
    )
    assert result["outcome"] == "failed" and not result["published"]
    assert result["error_code"] == "review_page_human_only"
    assert wiki.writes == []


# ─── {{후기 목록}} stays on product pages ─────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "{{후기 목록}}",
        "{{ 후기 목록 }}",
        "{{후기_목록}}",
        "{{틀:후기 목록}}",
        "{{ 틀 : 후기  목록 |제품=X}}",
        "{{Template:후기 목록}}",
    ],
)
def test_review_list_forms(text):
    assert has_review_list(f"== 후기 ==\n{text}\n")


@pytest.mark.parametrize(
    "text",
    [
        "후기 목록",
        "{{후기 목록록}}",
        "{{후기목록}}",
        "{{후기}}",
        "<!-- {{후기 목록}} -->",
        "<nowiki>{{후기 목록}}</nowiki>",
    ],
)
def test_not_a_review_list(text):
    assert not has_review_list(text)


class _Api:
    def __init__(self, text):
        self.text, self.posts = text, []

    def token(self, kind):
        return "csrf"

    def get(self, **params):
        revision = params.get("revids", 70)
        content = self.posts[-1]["text"] if self.posts else self.text
        page = {"pageid": 1, "ns": 0, "title": PRODUCT}
        page["revisions"] = [{"revid": revision, "slots": {"main": {"content": content}}}]
        return {"query": {"pages": [page]}}

    def post(self, **params):
        self.posts.append(params)
        return {"edit": {"result": "Success", "title": PRODUCT, "newrevid": 71}}


def _update(monkeypatch, old, new):
    api = _Api(old)
    monkeypatch.setattr(revisions, "WikiApi", lambda **kw: api)
    revisions.update_page(PRODUCT, new, base_revision_id=70, summary="s", **WIKI)
    return api


def test_edit_that_drops_the_review_list_is_refused(monkeypatch):
    old = "{{Case|이름=X}}\n본문\n== 후기 ==\n{{틀:후기 목록}}\n"
    with pytest.raises(ReviewPageError) as caught:
        _update(monkeypatch, old, "{{Case|이름=X}}\n새 본문\n")
    assert caught.value.code == "review_list_removed"


def test_edit_that_keeps_or_never_had_the_review_list_is_saved(monkeypatch):
    old = "{{Case|이름=X}}\n본문\n== 후기 ==\n{{후기 목록}}\n"
    assert _update(monkeypatch, old, "{{Case|이름=X}}\n새 본문\n== 후기 ==\n{{후기 목록}}\n").posts
    assert _update(monkeypatch, "{{Case|이름=X}}\n본문", "{{Case|이름=X}}\n새 본문").posts


def test_an_expired_session_is_a_readable_refusal(monkeypatch):
    def expired():
        raise PermissionError("OAuth 세션이 만료되었습니다. SFFWiki를 다시 연결하세요.")

    monkeypatch.setattr(direct_tools.context, "_write_session", expired)
    result = asyncio.run(
        tool_definition(mcp, "delete_wiki_page").fn(
            page_title=REVIEW, expected_page_id=10, base_revision_id=70, reason="r"
        )
    )
    assert result["ok"] is False and result["error_code"] == "permission_denied"
    assert "다시 연결" in result["message"]


FILES = {
    "파일:Mine.jpg": {"id": 21, "uploaders": ["alice"]},
    "파일:Shared.jpg": {"id": 22, "uploaders": ["alice"], "used_by": [10, 30]},
    "파일:Linked.jpg": {"id": 23, "uploaders": ["alice"], "linked_by": [31]},
    "파일:Bobs.jpg": {"id": 24, "uploaders": ["bob"]},
    "파일:Reuploaded.jpg": {"id": 25, "uploaders": ["alice", "bob"]},
    "파일:Hidden.jpg": {"id": 26, "uploaders": ["hidden-alice"]},
    "파일:Alias.jpg": {"id": 27, "uploaders": ["alice"], "redirect": True},
    "파일:Long.jpg": {"id": 28, "uploaders": ["alice"], "more": True},
    "파일:Broken.jpg": {"id": 29, "uploaders": ["alice"], "broken": True},
}


def _reasons(result):
    return {f["file"]: f.get("reason", "deletable") for f in result["files"]}


def test_the_dry_run_lists_every_photo_and_keeps_anything_unclear(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    assert _reasons(call()) == {
        "파일:Mine.jpg": "deletable",
        "파일:Shared.jpg": "used_elsewhere",
        "파일:Linked.jpg": "used_elsewhere",
        "파일:Bobs.jpg": "uploaded_by_someone_else",
        "파일:Reuploaded.jpg": "uploaded_by_someone_else",
        "파일:Hidden.jpg": "uploaded_by_someone_else",
        "파일:Alias.jpg": "file_redirect",
        "파일:Long.jpg": "incomplete_file_data",
        "파일:Broken.jpg": "lookup_failed",
    }
    assert not api.posts


def test_the_photo_list_follows_continuation(monkeypatch):
    files = {f"파일:P{i}.jpg": {"id": 40 + i, "uploaders": ["alice"]} for i in range(3)}
    _, call = _delete_review(monkeypatch, "alice", dry_run=True, files=files, image_pages=3)
    assert sorted(_reasons(call())) == sorted(files)


def test_pending_wiki_jobs_keep_every_photo(monkeypatch):
    _, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES, jobs=2)
    assert set(_reasons(call()).values()) == {"links_may_be_stale"}


def test_the_bare_review_index_takes_no_photos(monkeypatch):
    _, call = _delete_review(
        monkeypatch, "alice", dry_run=True, files=FILES, title=f"{PRODUCT}/후기"
    )
    assert "files" not in call()


def test_a_page_only_delete_does_not_read_or_touch_photos(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES)
    result = call()
    assert result["deleted"] and "file_deletions" not in result and "files" not in result
    assert [post["pageid"] for post in api.posts] == [10]
    assert api.file_reads == 0 and "파일:Mine.jpg" in api.files


def test_only_the_approved_photos_go_after_the_page(monkeypatch):
    files = {**FILES, "파일:Later.jpg": {"id": 30, "uploaders": ["alice"]}}
    # Later.jpg is eligible too, but the user approved only Mine.jpg.
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=files, ids=[21])
    result = call()
    assert [post["pageid"] for post in api.posts] == [10, 21]
    assert all(post["assertuser"] == "alice" for post in api.posts)
    assert result["file_deletions"] == [{"file": "파일:Mine.jpg", "deleted": True, "log_id": 121}]
    assert "파일:Later.jpg" in api.files


def test_an_approved_photo_that_is_no_longer_eligible_stops_everything(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21, 22])
    with pytest.raises(ValueError, match="22"):
        call()
    assert not api.posts


@pytest.mark.parametrize("title,dry_run", [(None, True), (f"{PRODUCT}/후기", False)])
def test_photo_ids_need_a_real_delete_of_a_review_with_an_author(monkeypatch, title, dry_run):
    api, call = _delete_review(
        monkeypatch, "alice", dry_run=dry_run, files=FILES, ids=[21], title=title
    )
    with pytest.raises(ValueError, match="delete_file_ids"):
        call()
    assert not api.posts


def test_a_photo_used_elsewhere_by_delete_time_is_kept(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_post = api.post

    def post(**params):
        result = original_post(**params)
        if params["pageid"] == 10:
            api.files["파일:Mine.jpg"]["used_by"] = [10, 40]
        return result

    api.post = post
    [report] = call()["file_deletions"]
    assert report["deleted"] is False and report["reason"] == "used_elsewhere"
    assert "파일:Mine.jpg" in api.files


@pytest.mark.parametrize(
    "setup,reason",
    [
        (
            {"post_error": WikiApiError("timeout", code="http_timeout", transient=True)},
            "delete_outcome_unknown",
        ),
        (
            {"post_response": {"delete": {"title": "파일:Mine.jpg", "scheduled": True}}},
            "delete_scheduled",
        ),
        (
            {"post_response": {"delete": {"title": "파일:Other.jpg", "logid": 5}}},
            "delete_outcome_unknown",
        ),
    ],
)
def test_an_uncertain_photo_delete_is_reported_as_unknown(monkeypatch, setup, reason):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    for key, value in setup.items():
        setattr(api, key, value)
    [report] = call()["file_deletions"]
    assert report == {"file": "파일:Mine.jpg", "deleted": None, "reason": reason}


def test_a_review_edited_during_the_photo_scan_is_not_deleted(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_file = api._file

    def file_and_edit(name):
        api.revision_after_scan = True
        return original_file(name)

    api._file = file_and_edit
    original_get = api.get

    def get(**params):
        payload = original_get(**params)
        page = (payload.get("query", {}).get("pages") or [{}])[0]
        if (
            getattr(api, "revision_after_scan", False)
            and page.get("revisions")
            and "titles" in params
        ):
            page["revisions"][0]["revid"] = 71
        return payload

    api.get = get
    with pytest.raises(ValueError, match="바뀌었습니다"):
        call()
    assert not api.posts


def test_an_api_warning_or_transclusion_keeps_the_photo(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    original_file = api._file

    def file(name):
        payload = original_file(name)
        if name == "파일:Mine.jpg":
            payload["warnings"] = {"fileusage": {"warnings": "disabled"}}
        return payload

    api._file = file
    assert _reasons(call())["파일:Mine.jpg"] == "lookup_failed"

    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    original_file = api._file

    def transcluded(name):
        payload = original_file(name)
        if name == "파일:Mine.jpg":
            payload["query"]["pages"][0]["transcludedin"] = [{"pageid": 50, "title": "Credits"}]
        return payload

    api._file = transcluded
    assert _reasons(call())["파일:Mine.jpg"] == "used_elsewhere"


def test_the_preview_survives_unreadable_job_counts_and_image_lists(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    original_get = api.get

    def get(**params):
        if params.get("meta") == "siteinfo":
            raise WikiApiError("timeout", code="http_timeout", transient=True)
        return original_get(**params)

    api.get = get
    assert set(_reasons(call()).values()) == {"links_may_be_stale"}

    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    original_get = api.get

    def broken_images(**params):
        if params.get("prop") == "images":
            raise WikiApiError("timeout", code="http_timeout", transient=True)
        return original_get(**params)

    api.get = broken_images
    assert call()["files"] == [{"file": "", "deletable": False, "reason": "incomplete_file_list"}]


def test_a_trailing_slash_index_takes_no_photos(monkeypatch):
    _, call = _delete_review(
        monkeypatch, "alice", dry_run=True, files=FILES, title=f"{PRODUCT}/후기/"
    )
    assert "files" not in call()


@pytest.mark.parametrize(
    "response,reason",
    [
        ("unexpected", "delete_outcome_unknown"),
        ({"delete": "unexpected"}, "delete_outcome_unknown"),
    ],
)
def test_a_malformed_photo_delete_response_is_unknown(monkeypatch, response, reason):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    api.post_response = response
    result = call()
    assert result["deleted"] and result["file_deletions"] == [
        {"file": "파일:Mine.jpg", "deleted": None, "reason": reason}
    ]


def test_jobs_queued_after_the_preview_keep_the_photo(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_post = api.post

    def post(**params):
        result = original_post(**params)
        if params["pageid"] == 10:
            api.jobs = 3
        return result

    api.post = post
    [report] = call()["file_deletions"]
    assert report == {"file": "파일:Mine.jpg", "deleted": False, "reason": "links_may_be_stale"}


@pytest.mark.parametrize(
    "stats",
    [
        {"query": {"statistics": {}}},
        {"query": {"statistics": {"jobs": "0"}}},
        {"query": {"statistics": {"jobs": False}}},
        {"query": {"statistics": "invalid"}},
        {"query": None},
        {"warnings": {"siteinfo": {"warnings": "x"}}, "query": {"statistics": {"jobs": 0}}},
    ],
)
def test_only_a_clean_explicit_zero_job_count_allows_photo_deletion(monkeypatch, stats):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_get = api.get
    reads = []

    def get(**params):
        if params.get("meta") == "siteinfo":
            reads.append(1)
            if len(reads) > 1:  # the preview-time read during this call is clean
                return stats
        return original_get(**params)

    api.get = get
    [report] = call()["file_deletions"]
    assert report == {"file": "파일:Mine.jpg", "deleted": False, "reason": "links_may_be_stale"}
    assert "파일:Mine.jpg" in api.files


def test_a_malformed_final_usage_list_keeps_the_photo_and_the_page_result(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_file = api._file

    def file(name):
        payload = original_file(name)
        if api._review_gone():
            payload["query"]["pages"][0]["fileusage"] = None
        return payload

    api._file = file
    result = call()
    assert result["deleted"] and result["verified"]
    assert result["file_deletions"] == [
        {"file": "파일:Mine.jpg", "deletable": False, "reason": "lookup_failed", "deleted": False}
    ]


def test_an_unexpected_error_on_one_photo_keeps_the_others_and_the_page_result(monkeypatch):
    files = {**FILES, "파일:Second.jpg": {"id": 31, "uploaders": ["alice"]}}
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=files, ids=[21, 31])
    original_post = api.post

    def post(**params):
        if params["pageid"] == 21:
            raise AttributeError("'str' object has no attribute 'get'")
        return original_post(**params)

    api.post = post
    result = call()
    assert result["deleted"]
    assert result["file_deletions"] == [
        {"file": "파일:Mine.jpg", "deleted": None, "reason": "delete_outcome_unknown"},
        {"file": "파일:Second.jpg", "deleted": True, "log_id": 131},
    ]


def test_a_malformed_redirect_list_keeps_the_photo(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_file = api._file

    def file(name):
        payload = original_file(name)
        if api._review_gone():
            payload["query"]["pages"][0]["redirects"] = None
        return payload

    api._file = file
    [report] = call()["file_deletions"]
    assert report["deleted"] is False and report["reason"] == "lookup_failed"
    assert "파일:Mine.jpg" in api.files


def test_a_boolean_log_id_is_not_a_confirmed_photo_delete(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    api.post_response = {"delete": {"title": "파일:Mine.jpg", "logid": True}}
    [report] = call()["file_deletions"]
    assert report == {"file": "파일:Mine.jpg", "deleted": None, "reason": "delete_outcome_unknown"}


def test_a_malformed_statistics_object_still_gives_a_preview(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    original_get = api.get

    def get(**params):
        if params.get("meta") == "siteinfo":
            return {"query": {"statistics": "invalid"}}
        return original_get(**params)

    api.get = get
    assert set(_reasons(call()).values()) == {"links_may_be_stale"}


def test_any_usage_row_after_the_review_is_gone_keeps_the_photo(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, ids=[21])
    original_file = api._file

    def file(name):
        payload = original_file(name)
        if api._review_gone():
            payload["query"]["pages"][0]["fileusage"] = [{"pageid": -1, "title": "Guide"}]
        return payload

    api._file = file
    [report] = call()["file_deletions"]
    assert report["deleted"] is False and report["reason"] == "used_elsewhere"


def test_a_malformed_verification_read_keeps_the_page_log_id(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES)
    original_get = api.get

    def get(**params):
        if api._review_gone() and params.get("pageids") == 10 and params.get("prop") == "info":
            return {"query": None}
        return original_get(**params)

    api.get = get
    result = call()
    assert result["status"] == "delete_outcome_unknown" and result["log_id"] == 9


def test_a_non_object_verification_response_keeps_the_page_log_id(monkeypatch):
    from app.integrations.mediawiki.errors import WikiUnavailableError

    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES)
    original_get = api.get

    def get(**params):
        if api._review_gone() and params.get("pageids") == 10 and params.get("prop") == "info":
            raise WikiUnavailableError("위키 API 응답이 JSON 객체가 아닙니다.")
        return original_get(**params)

    api.get = get
    result = call()
    assert result["status"] == "delete_outcome_unknown" and result["log_id"] == 9
