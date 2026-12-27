"""submit_review posts a review the user supplied, under the user's own account, and is the
only AI path that may create a review page."""

import asyncio
from types import SimpleNamespace

import pytest

from app.documents import reviews
from app.images import flow
from app.integrations.mediawiki import revisions
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server.main import mcp
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth

PRODUCT = "Fractal Design Node 202"
SESSION = SimpleNamespace(username="alice", wiki_cookies={"session": "abc"})
PHOTO = {"download_url": "https://files.example/1", "file_id": "f1", "file_name": "a.jpg"}


def snapshot(title, text="", exists=True, revision=854, namespace=0):
    return PageSnapshot(
        title,
        exists,
        revision if exists else None,
        None,
        text if exists else "",
        f"https://sffwiki.org/index.php/{title}",
        page_id=1 if exists else None,
        namespace=namespace,
    )


@pytest.fixture
def wiki(monkeypatch):
    """A product page, any number of existing reviews, and a record of every write."""
    state = SimpleNamespace(
        pages={PRODUCT: "{{Case|이름=Node 202}}\n본문"},
        created=[],
        updated=[],
        uploads=[],
        taken_on_save=set(),
        first={},
    )

    def get(title, wiki_cookies=None, revision_id=None):
        if title in state.pages:
            return snapshot(title, state.pages[title])
        return snapshot(title, exists=False)

    def create(title, text, *, summary, wiki_cookies, wiki_username):
        if title in state.taken_on_save:
            state.taken_on_save.discard(title)
            state.pages[title] = "someone else"
            raise WikiApiError("exists", code="articleexists")
        state.created.append((title, text, summary, wiki_username))
        state.pages[title] = text
        return snapshot(title, text, revision=900)

    def update(title, text, *, base_revision_id, summary, wiki_cookies, wiki_username):
        state.updated.append((title, text, base_revision_id, summary))
        return snapshot(title, text, revision=901)

    def upload(images, *, page_title, task_id, wiki_cookies, wiki_username, sites):
        done = sum(count for _, count in state.uploads)
        state.uploads.append((page_title, len(images)))
        return [
            {"status": "uploaded", "error_code": None, "filename": f"Review_{done + i + 1}.jpg"}
            for i in range(len(images))
        ]

    monkeypatch.setattr(reviews, "get_page_snapshot", get)
    monkeypatch.setattr(reviews, "create_review_page", create)
    monkeypatch.setattr(reviews, "update_page", update)
    monkeypatch.setattr(reviews, "upload_gallery_reports", upload)
    monkeypatch.setattr(reviews, "download_chatgpt_image", lambda photo: {"base64": "", **photo})
    monkeypatch.setattr(reviews, "_today", lambda: "2026-11-18")
    monkeypatch.setattr(
        reviews, "_first_revision", lambda title, cookies: state.first.get(title, {})
    )
    return state


def _verified_files(names):
    return {
        name: {
            "status": "verified",
            "filename": name,
            "mime": "image/jpeg",
            "width": 1000,
            "height": 800,
        }
        for name in names
    }


def submit(**kwargs):
    return reviews.submit_review(session=SESSION, **{"product_title": PRODUCT, **kwargs})


def test_dry_run_previews_without_writing(wiki):
    result = submit(
        review_text="조용하고 좋습니다.", photos=[PHOTO], source_url="https://x.example/1"
    )
    assert result["dry_run"] and not result["saved"]
    assert result["page_title"] == f"{PRODUCT}/후기/alice"
    assert result["review_list"] == "will_add"
    assert "|작성자=alice" in result["wikitext"] and "|대표 사진=사진 1.jpg" in result["wikitext"]
    assert "== 출처 ==\n* https://x.example/1" in result["wikitext"]
    assert not (wiki.created or wiki.updated or wiki.uploads)


def test_saves_as_the_user_with_photos_source_and_connects_the_product(wiki):
    result = submit(
        review_text="== 사용기 ==\n조용합니다.",
        setup="Ryzen 7 7700 | RTX 4060 LP",
        photos=[PHOTO, PHOTO],
        source_url="https://gall.dcinside.com/board/view/?id=sff&no=1",
        dry_run=False,
    )
    assert result["saved"] and result["page_title"] == f"{PRODUCT}/후기/alice"
    title, text, summary, user = wiki.created[0]
    assert user == "alice" and summary.startswith(reviews.SUMMARY + " [review ")
    assert text == (
        "{{후기\n|작성자=alice\n|작성일=2026-11-18\n"
        "|사용 구성=Ryzen 7 7700 &#124; RTX 4060 LP\n|대표 사진=Review_1.jpg\n}}\n\n"
        "== 사용기 ==\n조용합니다.\n\n"
        '== 사진 ==\n<gallery mode="packed" heights="200">\n'
        "파일:Review_2.jpg\n</gallery>\n\n"
        "== 출처 ==\n* https://gall.dcinside.com/board/view/?id=sff&no=1\n"
    )
    assert wiki.uploads == [(title, 1), (title, 1)]
    product_title, product_text, base, _ = wiki.updated[0]
    assert product_title == PRODUCT and base == 854
    assert product_text.endswith("본문\n\n== 후기 ==\n{{후기 목록}}\n")
    assert result["review_list"] == {"status": "added", "revision_id": 901}


def test_numbers_a_second_review_and_keeps_an_existing_list(wiki):
    wiki.pages[f"{PRODUCT}/후기/alice"] = "first"
    wiki.pages[PRODUCT] += "\n== 후기 ==\n{{후기 목록}}"
    result = submit(review_text="두 번째", dry_run=False)
    assert result["page_title"] == f"{PRODUCT}/후기/alice 2"
    assert result["review_list"] == {"status": "already"}
    assert not wiki.updated


def test_takes_the_next_number_when_the_title_is_taken_during_save(wiki):
    wiki.taken_on_save.add(f"{PRODUCT}/후기/alice")
    result = submit(review_text="경합", dry_run=False)
    assert result["page_title"] == f"{PRODUCT}/후기/alice 2"


def test_a_failed_product_connection_keeps_the_review(wiki, monkeypatch):
    def conflict(*args, **kwargs):
        raise ValueError("편집 충돌")

    monkeypatch.setattr(reviews, "update_page", conflict)
    result = submit(review_text="본문", dry_run=False)
    assert result["saved"] and result["review_list"]["status"] == "failed"


@pytest.mark.parametrize(
    "kwargs,code",
    [
        ({"review_text": "  "}, "empty_review"),
        ({"product_title": "없는 제품", "review_text": "x"}, "product_missing"),
        ({"product_title": f"{PRODUCT}/후기/bob", "review_text": "x"}, "not_a_product"),
        ({"review_text": "x", "source_url": "javascript:alert(1)"}, "invalid_source_url"),
        ({"review_text": "x", "source_url": "https://a.example/b c"}, "invalid_source_url"),
        ({"review_text": "{{후기|작성자=bob}}"}, "nested_review_box"),
        ({"review_text": "{{subst:후기|작성자=bob}}"}, "nested_review_box"),
        ({"review_text": "{{ 틀:후<!-- -->기 |작성자=bob}}"}, "nested_review_box"),
        ({"review_text": "{{ {{x}} |작성자=bob}}"}, "dynamic_template"),
        (
            {"review_text": "본문 <!-- 숨김", "source_url": "https://a.example/1"},
            "unclosed_comment",
        ),
        ({"product_title": "대문", "review_text": "x"}, "not_a_product"),
    ],
)
def test_rejects_requests_that_are_not_a_user_review(wiki, kwargs, code):
    wiki.pages[f"{PRODUCT}/후기/bob"] = "bob's review"
    wiki.pages["대문"] = "SFFWiki에 오신 것을 환영합니다."
    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(dry_run=False, **kwargs)
    assert caught.value.error_code == code
    assert not (wiki.created or wiki.updated or wiki.uploads)


def test_rejects_a_redirect_product(wiki):
    wiki.pages["Node202"] = "#넘겨주기 [[Fractal Design Node 202]]"
    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(product_title="Node202", review_text="x")
    assert caught.value.error_code == "product_is_redirect"


# ─── the one write path past the review guard ──────────────────────────────


def test_create_review_page_only_creates_review_titles(monkeypatch):
    calls = []

    class Api:
        def __init__(self, **kwargs):
            pass

        def token(self, kind):
            return "t"

        def post(self, **params):
            calls.append(params)
            return {"edit": {"result": "Success", "newrevid": 5, "title": params["title"]}}

    monkeypatch.setattr(revisions, "WikiApi", Api)
    monkeypatch.setattr(revisions, "get_page_snapshot", lambda t, **kw: snapshot(t, "x"))
    wiki = dict(wiki_cookies={"session": "abc"}, wiki_username="alice")
    with pytest.raises(ValueError):
        revisions.create_review_page(PRODUCT, "본문", summary="s", **wiki)
    revisions.create_review_page(f"{PRODUCT}/후기/alice", "본문", summary="s", **wiki)
    assert calls[0]["createonly"] == 1 and calls[0]["assertuser"] == "alice"
    # Ordinary edits still refuse review pages.
    with pytest.raises(ReviewPageError):
        revisions.update_page(
            f"{PRODUCT}/후기/alice", "새 본문", base_revision_id=854, summary="s", **wiki
        )


def test_tool_accepts_chat_photos_and_reports_input_errors(wiki, monkeypatch):
    _stub_tool_auth(monkeypatch)
    tool = tool_definition(mcp, "submit_review")
    assert tool.meta == {"openai/fileParams": ["photos"]}
    result = asyncio.run(tool.fn(product_title="없는 제품", review_text="x"))
    assert result == {
        "saved": False,
        "error_code": "product_missing",
        "message": "문서 '없는 제품'가 없습니다.",
    }


def test_setup_cannot_reopen_the_box_to_change_the_author(wiki):
    # The comment trick from review: hide our closing braces, then supply 작성자 in the body.
    result = submit(setup="<!--", review_text="-->\n|작성자=bob\n}}\n본문", dry_run=False)
    text = wiki.created[0][1]
    assert result["saved"] and "|작성자=alice\n" in text
    assert "|사용 구성=&lt;!--\n" in text and "<!--" not in text.split("}}", 1)[0]


def test_setup_markup_is_shown_as_text(wiki):
    submit(review_text="x", setup="{{CPU}} [[분류:광고]] __NOTOC__ ~~~~", dry_run=False)
    head = wiki.created[0][1].split("}}\n", 1)[0]
    assert (
        "{{CPU" not in head and "[[" not in head and "__NOTOC__" not in head and "~~~~" not in head
    )


def test_source_url_braces_and_pipes_cannot_become_markup(wiki):
    submit(review_text="x", source_url="https://e.example/{{후기|작성자=bob}}?a='b'", dry_run=False)
    text = wiki.created[0][1]
    assert "== 출처 ==\n* https://e.example/%7B%7B후기%7C작성자=bob%7D%7D?a=%27b%27\n" in text
    assert text.count("{{후기") == 1


def test_a_timeout_after_a_successful_save_is_not_a_failure(wiki, monkeypatch):
    def create(title, text, **kwargs):
        # MediaWiki expands the signature, so the stored text differs from what was sent.
        wiki.pages[title] = text.replace("~~~~", "[[사용자:alice|alice]] 2026-11-18")
        wiki.first[title] = {"user": "alice", "comment": kwargs["summary"]}
        raise WikiApiError("timeout", code="publication_unconfirmed", transient=True)

    monkeypatch.setattr(reviews, "create_review_page", create)
    result = submit(review_text="한 번만 ~~~~", dry_run=False)
    assert result["saved"] is True and result["page_title"] == f"{PRODUCT}/후기/alice"
    assert f"{PRODUCT}/후기/alice 2" not in wiki.pages


def test_an_unreadable_outcome_is_reported_as_unknown_with_the_photos(wiki, monkeypatch):
    def create(title, text, **kwargs):
        monkeypatch.setattr(reviews, "get_page_snapshot", broken)
        raise WikiApiError("timeout", code="publication_unconfirmed", transient=True)

    def broken(*args, **kwargs):
        raise WikiApiError("down", transient=True)

    monkeypatch.setattr(reviews, "create_review_page", create)
    result = submit(review_text="x", photos=[PHOTO], dry_run=False)
    assert result["saved"] == "unknown" and result["error_code"] == "save_outcome_unknown"
    assert result["page_title"] == f"{PRODUCT}/후기/alice"
    assert result["photos"][0]["filename"] == "Review_1.jpg"


def test_a_failed_save_after_upload_still_reports_the_uploaded_photos(wiki, monkeypatch):
    def create(title, text, **kwargs):
        raise WikiApiError("protected", code="protectedtitle")

    monkeypatch.setattr(reviews, "create_review_page", create)
    result = submit(review_text="x", photos=[PHOTO], dry_run=False)
    assert result == {
        "saved": False,
        "error_code": "protectedtitle",
        "message": "protected",
        "photos": [{"status": "uploaded", "error_code": None, "filename": "Review_1.jpg"}],
    }


def test_a_page_someone_else_created_during_a_timeout_takes_the_next_number(wiki, monkeypatch):
    calls = []

    def create(title, text, **kwargs):
        calls.append(title)
        if len(calls) == 1:
            wiki.pages[title] = "bob got here first"
            wiki.first[title] = {"user": "bob", "comment": "bob's review"}
            raise WikiApiError("timeout", code="publication_unconfirmed", transient=True)
        wiki.pages[title] = text
        return snapshot(title, text, revision=900)

    monkeypatch.setattr(reviews, "create_review_page", create)
    result = submit(review_text="x", dry_run=False)
    assert calls == [f"{PRODUCT}/후기/alice", f"{PRODUCT}/후기/alice 2"]
    assert result["saved"] and result["page_title"] == f"{PRODUCT}/후기/alice 2"


@pytest.mark.parametrize(
    "text",
    ["{{풀기:후기|작성자=bob}}", "{{안전풀기:후기|작성자=bob}}", "{{Template:후기|작성자=bob}}"],
)
def test_any_prefix_before_the_review_box_is_refused(wiki, text):
    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(review_text=text)
    assert caught.value.error_code == "nested_review_box"


def test_a_wrapped_product_infobox_still_counts_as_a_product(wiki):
    wiki.pages["Wrapped Case"] = "<div>{{Case|이름=Wrapped Case}}</div>\n본문"
    assert submit(product_title="Wrapped Case", review_text="x")["page_title"] == (
        "Wrapped Case/후기/alice"
    )


def test_a_literal_comment_opener_in_nowiki_is_allowed(wiki):
    result = submit(review_text="<nowiki><!--</nowiki> 정상 후기", source_url="https://a.example/1")
    assert "<nowiki><!--</nowiki> 정상 후기" in result["wikitext"]


def test_a_transport_error_on_one_photo_keeps_the_uploaded_ones(wiki, monkeypatch):
    def upload(images, *, page_title, **kwargs):
        if wiki.uploads:
            raise TimeoutError("read timeout")
        wiki.uploads.append((page_title, len(images)))
        return [{"status": "uploaded", "error_code": None, "filename": "Review_1.jpg"}]

    monkeypatch.setattr(reviews, "upload_gallery_reports", upload)
    result = submit(review_text="x", photos=[PHOTO, PHOTO], dry_run=False)
    assert result["saved"] and result["photos"] == [
        {"status": "uploaded", "error_code": None, "filename": "Review_1.jpg"},
        {"status": "failed", "error_code": "upload_error", "filename": None},
    ]
    assert "|대표 사진=Review_1.jpg" in wiki.created[0][1]
    assert "== 사진 ==" not in wiki.created[0][1]


def _timeout_after(wiki, first):
    """A save that lands but whose response is lost; first() gives the stored first revision."""

    def create(title, text, **kwargs):
        wiki.pages[title] = "stored"
        wiki.first[title] = first(kwargs["summary"])
        raise WikiApiError("timeout", code="publication_unconfirmed", transient=True)

    return create


def test_a_hidden_first_summary_leaves_the_outcome_unknown(wiki, monkeypatch):
    monkeypatch.setattr(
        reviews, "create_review_page", _timeout_after(wiki, lambda s: {"commenthidden": True})
    )
    result = submit(review_text="x", dry_run=False)
    assert result["saved"] == "unknown" and result["page_title"] == f"{PRODUCT}/후기/alice"
    assert f"{PRODUCT}/후기/alice 2" not in wiki.pages


def test_the_same_users_other_review_is_not_mistaken_for_this_one(wiki, monkeypatch):
    calls = []
    other = _timeout_after(
        wiki, lambda s: {"user": "alice", "comment": reviews.SUMMARY + " [review 0]"}
    )

    def create(title, text, **kwargs):
        calls.append(title)
        if len(calls) == 1:
            return other(title, text, **kwargs)
        wiki.pages[title] = text
        return snapshot(title, text, revision=900)

    monkeypatch.setattr(reviews, "create_review_page", create)
    result = submit(review_text="두 번째 글", dry_run=False)
    assert result["page_title"] == f"{PRODUCT}/후기/alice 2"


@pytest.mark.parametrize(
    "text", ["{{#if:후기|좋음|나쁨}}", "{{#invoke:후기|main}}", "{{후기 목록}}"]
)
def test_parser_functions_and_other_templates_are_allowed(wiki, text):
    assert text in submit(review_text=text)["wikitext"]


@pytest.mark.parametrize("text", ["<nowiki/><!--</nowiki>", "<code><!--</code>"])
def test_tags_that_do_not_hide_a_comment_opener_are_still_caught(wiki, text):
    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(review_text=text, source_url="https://a.example/1")
    assert caught.value.error_code == "unclosed_comment"


def test_general_main_namespace_article_accepts_reviews(wiki):
    wiki.pages["CPU 구매 가이드"] = "{{#if:|{{CPU|이름=Example}}|CPU 구매 가이드}}\n본문"
    result = submit(
        product_title="CPU 구매 가이드", review_text="가이드대로 조립해 본 후기", dry_run=False
    )
    assert result["saved"] is True
    assert result["page_title"] == "CPU 구매 가이드/후기/alice"
    assert result["review_list"] == {"status": "added", "revision_id": 901}


def test_blocked_source_post_is_reported_as_text(wiki, monkeypatch):
    from app.sources.errors import http_failure

    src = "https://quasarzone.com/bbs/qb_saleinfo/views/1"
    monkeypatch.setattr(
        reviews, "fetch_post_images", lambda url, max_images=20: ([], http_failure(url, 403))
    )
    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(source_url=src, extract_source_photos=True)
    assert "HTTP 403" in str(caught.value) and "{" not in str(caught.value)


def test_submit_review_auto_extracts_and_uploads_source_post_photos(wiki, monkeypatch):
    from tests.image_samples import jpeg

    src = "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1816214&page=1"
    img1 = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=1"
    img2 = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=2"
    seen_referers = []
    uploaded_provenance = []

    monkeypatch.setattr(
        reviews,
        "fetch_post_images",
        lambda url, max_images=20: (
            [
                {"image_url": img1, "alt": "", "source_page_url": url},
                {"image_url": img2, "alt": "", "source_page_url": url},
            ],
            None,
        ),
    )

    def fake_fetch_image(image_url, *, referer=""):
        seen_referers.append((image_url, referer))
        return jpeg(1000, 800), {
            "status": "validated",
            "mime": "image/jpeg",
            "width": 1000,
            "height": 800,
        }

    counter = {"n": 0}

    def fake_upload(payload, *, page_title, provenance, **kwargs):
        counter["n"] += 1
        uploaded_provenance.append((payload["filename"], provenance["source_page_url"]))
        return {
            "upload_status": "uploaded",
            "provenance_status": "written",
            "filename": f"Post_{counter['n']}.jpg",
        }

    monkeypatch.setattr(reviews, "fetch_external_image", fake_fetch_image)
    monkeypatch.setattr(flow, "upload_representative_image", fake_upload)
    monkeypatch.setattr(flow, "verify_wiki_files", _verified_files)

    preview = submit(
        review_text="원문 그대로 보존된 후기",
        source_url=src,
        extract_source_photos=True,
        dry_run=True,
    )
    assert preview["dry_run"] and preview["photo_count"] == 2
    assert preview["extracted_photo_urls"] == [img1, img2]
    assert not seen_referers

    result = submit(
        review_text="원문 그대로 보존된 후기",
        source_url=src,
        extract_source_photos=True,
        dry_run=False,
    )
    assert result["saved"] is True
    assert sorted(seen_referers) == [(img1, src), (img2, src)]
    # viewimage.php script filename is omitted so MediaWiki uses a clean page-based filename.
    assert uploaded_provenance == [(None, src), (None, src)]
    saved = wiki.created[0][1]
    assert "|대표 사진=Post_1.jpg\n" in saved
    assert '== 사진 ==\n<gallery mode="packed" heights="200">\n파일:Post_2.jpg\n</gallery>' in saved
    assert f"== 출처 ==\n* {src}\n" in saved


def test_submit_review_rejects_chatgpt_url_in_photo_urls_and_missing_source_url(wiki):
    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(
            review_text="x",
            photo_urls=["https://files.oaiusercontent.com/abc.jpg"],
            dry_run=False,
        )
    assert caught.value.error_code == "use_photo_parameter"

    with pytest.raises(reviews.ReviewInputError) as caught:
        submit(review_text="x", extract_source_photos=True, dry_run=False)
    assert caught.value.error_code == "source_url_required"


def test_the_tool_posts_in_one_call_by_default(wiki, monkeypatch):
    _stub_tool_auth(monkeypatch)
    tool = tool_definition(mcp, "submit_review")
    assert tool.parameters["properties"]["dry_run"]["default"] is False
    result = asyncio.run(tool.fn(product_title=PRODUCT, review_text="바로 올려 주세요."))
    assert result["saved"] is True and wiki.created[0][0] == f"{PRODUCT}/후기/alice"


def test_a_text_only_review_keeps_the_users_text_exactly(wiki):
    text = "3개월째 쓰고 있습니다.\n거실 TV 옆에 두기 좋아요.\n\n아쉬운 점: 전원 버튼이 옆면에 있음 ㅠㅠ"
    submit(review_text=f"  {text}\n", dry_run=False)
    saved = wiki.created[0][1]
    assert saved == ("{{후기\n|작성자=alice\n|작성일=2026-11-18\n}}\n\n" + text + "\n")
    assert "==" not in saved and not wiki.uploads


def test_one_photo_goes_only_into_the_box(wiki):
    submit(review_text="사진 한 장", photos=[PHOTO], dry_run=False)
    saved = wiki.created[0][1]
    assert "|대표 사진=Review_1.jpg\n" in saved and "<gallery" not in saved


@pytest.mark.parametrize(
    "before,after",
    [
        (
            "본문\n\n[[분류:케이스]]\n[[분류:ITX]]\n",
            "본문\n\n== 후기 ==\n{{후기 목록}}\n\n[[분류:케이스]]\n[[분류:ITX]]\n",
        ),
        (
            "본문\n\n== 각주 ==\n<references />\n\n[[분류:케이스]]\n",
            "본문\n\n== 후기 ==\n{{후기 목록}}\n\n== 각주 ==\n<references />\n\n[[분류:케이스]]\n",
        ),
        (
            "본문\n\n== 후기 ==\n\n[[분류:케이스]]\n",
            "본문\n\n== 후기 ==\n{{후기 목록}}\n\n[[분류:케이스]]\n",
        ),
        (
            "본문\n\n== 후기 ==\n좋다.\n\n== 각주 ==\n<references />\n",
            "본문\n\n== 후기 ==\n좋다.\n{{후기 목록}}\n\n== 각주 ==\n<references />\n",
        ),
        ("본문", "본문\n\n== 후기 ==\n{{후기 목록}}\n"),
    ],
)
def test_the_review_list_goes_before_closing_sections_and_categories_once(wiki, before, after):
    box = "{{Case|이름=Node 202}}\n"
    wiki.pages[PRODUCT] = box + before
    submit(review_text="좋습니다.", dry_run=False)
    assert wiki.updated[0][1] == box + after
    # A second review finds the list and leaves the page alone.
    wiki.pages[PRODUCT] = wiki.updated[0][1]
    again = submit(review_text="또 씁니다.", dry_run=False)
    assert again["review_list"] == {"status": "already"} and len(wiki.updated) == 1


def test_external_review_photos_keep_order_and_individual_failures(wiki, monkeypatch):
    urls = [f"https://cdn.example/{n}.jpg" for n in range(5)]
    uploaded = []

    def fetch_image(url, *, referer=""):
        if url == urls[1]:
            return None, {"error_code": "download_timeout"}
        if url == urls[2]:
            raise RuntimeError("crashed")
        return b"x", {"mime": "image/jpeg", "width": 1000, "height": 800}

    def upload(payload, *, sites, wiki_cookies, **kwargs):
        assert wiki_cookies == SESSION.wiki_cookies
        uploaded.append((payload["filename"], id(sites)))
        if payload["filename"] == "3.jpg":
            raise ConnectionError("lost")
        return {
            "upload_status": "reused",
            "provenance_status": "written",
            "filename": f"Wiki_{payload['filename']}",
        }

    monkeypatch.setattr(reviews, "fetch_external_image", fetch_image)
    monkeypatch.setattr(flow, "upload_representative_image", upload)
    monkeypatch.setattr(flow, "verify_wiki_files", _verified_files)
    result = submit(review_text="사진", photo_urls=urls, dry_run=False)
    assert [name for name, _ in uploaded] == ["0.jpg", "3.jpg", "4.jpg"]
    assert len({sites for _, sites in uploaded}) == 1
    assert [
        (p["image_url"], p["status"], p["error_code"], p["filename"]) for p in result["photos"]
    ] == [
        (urls[0], "reused", None, "Wiki_0.jpg"),
        (urls[1], "failed", "download_timeout", None),
        (urls[2], "failed", "upload_error", None),
        (urls[3], "failed", "upload_error", None),
        (urls[4], "reused", None, "Wiki_4.jpg"),
    ]


def test_a_gap_in_review_numbers_is_reused(wiki):
    for suffix in ("", " 3"):
        wiki.pages[f"{PRODUCT}/후기/alice{suffix}"] = "x"
    assert submit(review_text="x")["page_title"] == f"{PRODUCT}/후기/alice 2"


def test_the_first_rejected_chat_photo_is_named(wiki, monkeypatch):
    from app.images.files import ImageRejected

    def download(photo):
        if photo["file_id"] != "ok":
            raise ImageRejected("invalid_image", photo["file_id"])
        return {"base64": "", **photo}

    monkeypatch.setattr(reviews, "download_chatgpt_image", download)
    photos = [{**PHOTO, "file_id": name} for name in ("ok", "bad2", "bad3")]
    with pytest.raises(reviews.ReviewInputError, match="사진 2: bad2") as caught:
        submit(review_text="x", photos=photos, dry_run=False)
    assert caught.value.error_code == "invalid_image" and not wiki.uploads
