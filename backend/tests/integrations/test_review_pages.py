"""Review subpages are written by people only; the AI may read them but never write them."""

import asyncio

import pytest

from app.core.titles import has_review_list, is_review_title
from app.documents import pipeline
from app.integrations.mediawiki import deletions, moves, revisions
from app.integrations.mediawiki.errors import ReviewPageError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server.main import mcp
from app.mcp_server.tools import direct as direct_tools
from app.products import search
from app.products.projection import public_product_document
from app.publication import engine as publication_engine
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

    files maps a file title to (page id, uploaders of every version, ids of pages using it).
    Deleting the review removes its own file links, as MediaWiki does.
    """

    def __init__(self, creator, files=None):
        self.creator = creator
        self.files = dict(files or {})
        self.posts = []

    def userinfo(self, *props):
        return {"id": 3, "name": "alice", "rights": ["read", "delete"]}

    def token(self, kind):
        return "csrf"

    def _review_gone(self):
        return any(post["pageid"] == 10 for post in self.posts)

    def get(self, **params):
        if params.get("rvdir") == "newer":
            if self.creator == "hidden-alice":
                revision = {"user": "alice", "userhidden": True}
            else:
                revision = {} if self.creator is None else {"user": self.creator}
            return {"query": {"pages": [{"pageid": 10, "revisions": [revision]}]}}
        if params.get("prop") == "images":
            images = [] if self._review_gone() else [{"title": name} for name in self.files]
            return {"query": {"pages": [{"pageid": 10, "images": images}]}}
        if str(params.get("titles", "")).startswith("파일:"):
            name = params["titles"]
            if name not in self.files:
                return {"query": {"pages": [{"title": name, "ns": 6, "missing": True}]}}
            page_id, uploaders, usage = self.files[name]
            using = [u for u in usage if not (u == 10 and self._review_gone())]
            versions = [
                {"user": "alice", "userhidden": True} if u == "hidden-alice" else {"user": u}
                for u in uploaders
            ]
            page = {
                "title": name,
                "ns": 6,
                "pageid": page_id,
                "imagerepository": "local",
                "imageinfo": versions,
                "fileusage": [{"pageid": u, "title": f"page {u}"} for u in using],
            }
            return {"query": {"pages": [page]}}
        if self._review_gone():
            return {"query": {"pages": [{"title": REVIEW, "ns": 0, "pageid": 10, "missing": True}]}}
        page = {
            "title": REVIEW,
            "ns": 0,
            "pageid": 10,
            "revisions": [{"revid": 70, "slots": {"main": {"content": "후기"}}}],
        }
        return {"query": {"pages": [page]}}

    def post(self, **params):
        self.posts.append(params)
        if params["pageid"] == 10:
            return {"delete": {"title": REVIEW, "logid": 9}}
        for name, (page_id, _, _) in list(self.files.items()):
            if page_id == params["pageid"]:
                del self.files[name]
                return {"delete": {"title": name, "logid": 100 + page_id}}
        raise AssertionError(params)


def _delete_review(monkeypatch, creator, dry_run, files=None, delete_files=False):
    api = ReviewDeleteApi(creator, files)
    monkeypatch.setattr(deletions, "WikiApi", lambda **kwargs: api)
    call = lambda: deletions.delete_page(  # noqa: E731
        REVIEW.replace(" ", "_"),
        expected_page_id=10,
        base_revision_id=70,
        reason="작성자 요청",
        dry_run=dry_run,
        delete_files=delete_files,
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
    "파일:Mine.jpg": (21, ["alice"], [10]),
    "파일:Shared.jpg": (22, ["alice"], [10, 30]),
    "파일:Bobs.jpg": (23, ["bob"], [10]),
    "파일:Edited.jpg": (24, ["bob", "alice"], [10]),
    "파일:Hidden.jpg": (25, ["hidden-alice"], [10]),
}


def test_the_dry_run_lists_review_photos_and_which_can_go(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=True, files=FILES)
    files = {f["file"]: f for f in call()["files"]}
    assert files["파일:Mine.jpg"]["deletable"] is True
    assert files["파일:Shared.jpg"]["reason"] == "used_elsewhere"
    assert files["파일:Shared.jpg"]["used_by"] == ["page 30"]
    for name in ("파일:Bobs.jpg", "파일:Edited.jpg", "파일:Hidden.jpg"):
        assert files[name]["reason"] == "uploaded_by_someone_else"
    assert not api.posts


def test_photos_stay_unless_the_user_agreed(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES)
    result = call()
    assert result["deleted"] and "file_deletions" not in result
    assert [post["pageid"] for post in api.posts] == [10]
    assert "파일:Mine.jpg" in api.files


def test_agreed_photos_go_after_the_page_and_others_stay(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, delete_files=True)
    result = call()
    assert [post["pageid"] for post in api.posts] == [10, 21]
    assert all(post["assertuser"] == "alice" for post in api.posts)
    reports = {r["file"]: r for r in result["file_deletions"]}
    assert reports["파일:Mine.jpg"] == {"file": "파일:Mine.jpg", "deleted": True, "log_id": 121}
    assert not reports["파일:Shared.jpg"]["deleted"]
    assert not reports["파일:Bobs.jpg"]["deleted"]
    assert set(api.files) == set(FILES) - {"파일:Mine.jpg"}


def test_a_photo_that_gains_another_user_before_deletion_is_kept(monkeypatch):
    api, call = _delete_review(monkeypatch, "alice", dry_run=False, files=FILES, delete_files=True)
    original_post = api.post

    def post(**params):
        result = original_post(**params)
        if params["pageid"] == 10:
            api.files["파일:Mine.jpg"] = (21, ["alice"], [10, 40])  # used elsewhere meanwhile
        return result

    api.post = post
    reports = {r["file"]: r for r in call()["file_deletions"]}
    assert reports["파일:Mine.jpg"]["deleted"] is False
    assert reports["파일:Mine.jpg"]["reason"] == "used_elsewhere"
    assert "파일:Mine.jpg" in api.files


def test_delete_files_is_refused_for_a_page_that_is_not_a_review(monkeypatch):
    from tests.integrations.test_page_deletions import FakeApi

    fake = FakeApi()
    monkeypatch.setattr(deletions, "WikiApi", lambda **kwargs: fake)
    with pytest.raises(ValueError, match="후기 문서"):
        deletions.delete_page(
            "삭제 검토 문서",
            expected_page_id=10,
            base_revision_id=70,
            reason="r",
            delete_files=True,
            **WIKI,
        )
    assert not fake.posts
