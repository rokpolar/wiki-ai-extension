"""미디어위키 연동 테스트 — URL, 저장 흐름, 충돌 정책, 업로드, TemplateData, Action API."""

import base64
from unittest.mock import MagicMock

import pytest
import requests

from app.integrations.mediawiki import (
    MediaWikiNotConfigured,
    WikiApi,
    WikiApiError,
    WikiPermissionError,
    WikiUnavailableError,
    api_url,
    find_representative_image_param,
    get_templates_data,
    is_logged_in,
    list_page_titles,
    pages,
    sanitize_upload_filename,
    site,
    strip_template_namespace,
    templatedata,
    upload_gallery_images,
    upload_representative_image,
    uploads,
)


def _page(exists: bool, text: str = "") -> MagicMock:
    page = MagicMock()
    page.exists = exists
    page.text.return_value = text
    page.name = "p"
    return page


def _site(pages_by_title: dict) -> MagicMock:
    fake = MagicMock()
    fake.pages = pages_by_title
    return fake


# ─── 설정/URL ──────────────────────────────────────────────────────────────


def test_api_url_prefers_public_https_over_internal_http(monkeypatch):
    monkeypatch.setattr("app.core.config.settings.MW_SITE_URL", "http://sffwiki/")
    monkeypatch.setattr("app.core.config.settings.MW_PUBLIC_URL", "https://sffwiki.org/")
    assert api_url() == "https://sffwiki.org/api.php"


def test_missing_site_url_raises(monkeypatch):
    monkeypatch.setattr("app.core.config.settings.MW_SITE_URL", "")
    with pytest.raises(MediaWikiNotConfigured):
        api_url()


def test_strip_template_namespace():
    assert strip_template_namespace("틀:인물정보") == "인물정보"
    assert strip_template_namespace("Template:Infobox") == "Infobox"
    assert strip_template_namespace("인물정보") == "인물정보"


def test_is_logged_in():
    assert is_logged_in({"id": 3, "name": "Kim"})
    assert not is_logged_in({"id": 0, "name": "1.2.3.4", "anon": True})
    # formatversion=1 스타일(anon: "")이라도 id=0이면 익명이다
    assert not is_logged_in({"id": 0, "name": "1.2.3.4", "anon": ""})


# ─── 저장 흐름 ─────────────────────────────────────────────────────────────


def test_list_page_titles_merges_search_and_prefix(monkeypatch):
    def fake_get(_action, **params):
        if params.get("list") == "search":
            return {"query": {"search": [{"title": "DAN A4"}]}}
        if params["apnamespace"] == 0:
            return {"query": {"allpages": [{"title": "DAN A4"}, {"title": "DAN C4"}]}}
        return {"query": {"allpages": []}}

    fake = MagicMock()
    fake.get = fake_get
    monkeypatch.setattr(pages, "readonly_site", lambda: fake)
    assert list_page_titles(prefix="DAN", limit=10) == ["DAN A4", "DAN C4"]


# ─── 사이트 권한 ───────────────────────────────────────────────────────────


def test_assert_can_edit_requires_edit_right():
    fake = MagicMock()
    fake.logged_in = True
    fake.get.return_value = {"query": {"userinfo": {"rights": ["read"]}}}
    with pytest.raises(WikiPermissionError, match="편집 권한"):
        site.assert_can_edit(fake)
    fake.get.assert_called_once_with("query", meta="userinfo", uiprop="rights")


def test_refresh_wiki_cookies_rejects_anonymous(monkeypatch):
    api = MagicMock()
    api.userinfo.return_value = {"id": 0, "anon": True}
    monkeypatch.setattr(site, "WikiApi", lambda **_kw: api)
    with pytest.raises(WikiPermissionError):
        site.refresh_wiki_cookies({"s": "1"})


def test_refresh_wiki_cookies_propagates_outage(monkeypatch):
    api = MagicMock()
    api.userinfo.side_effect = WikiUnavailableError("down")
    monkeypatch.setattr(site, "WikiApi", lambda **_kw: api)
    with pytest.raises(WikiUnavailableError):
        site.refresh_wiki_cookies({"s": "1"})


# ─── 업로드 ────────────────────────────────────────────────────────────────


def test_find_representative_image_param():
    assert find_representative_image_param({"params": {"이름": {}, "사진": {}}}) == "사진"
    assert find_representative_image_param({"params": {"제품 사진": {}}}) == "제품 사진"
    assert find_representative_image_param(None) == "사진"


def test_sanitize_upload_filename_uses_content_hash_and_real_extension():
    import hashlib

    digest = hashlib.sha256(b"img").hexdigest()[:12]
    assert (
        sanitize_upload_filename("갤럭시 S25", "image/jpeg", content=b"img", task_id="t1")
        == f"ai_doc_t1_{digest}.jpg"
    )
    assert (
        sanitize_upload_filename("DAN C4-SFX", "image/png", content=b"img", task_id="x")
        == f"DAN_C4-SFX_{digest}.png"
    )
    # 원본 이름은 살리되 확장자는 실제 MIME을 따른다
    assert (
        sanitize_upload_filename("x", "image/png", "dir/사진 1.jpg", content=b"img")
        == f"사진_1_{digest}.png"
    )


def test_different_images_with_same_name_get_different_filenames():
    first = sanitize_upload_filename("p", "image/png", "photo.png", content=b"one")
    second = sanitize_upload_filename("p", "image/png", "photo.png", content=b"two")
    assert first != second


def test_long_filename_stays_under_mediawiki_limit():
    name = sanitize_upload_filename("p", "image/png", "가" * 300 + ".png", content=b"x")
    assert len(name.encode()) <= 200
    assert name.endswith(".png")


def _fake_upload_site(*responses):
    fake = MagicMock()
    fake.upload.side_effect = list(responses)
    return fake


def _image(content: bytes = b"img", filename: str | None = "photo.jpg") -> dict:
    return {
        "mime": "image/jpeg",
        "base64": base64.b64encode(content).decode(),
        "filename": filename,
    }


def test_upload_never_ignores_warnings(monkeypatch):
    fake = _fake_upload_site({"result": "Success", "filename": "photo_x.jpg"})
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    name = upload_representative_image(
        _image(),
        page_title="문서",
        task_id="task-1",
        wiki_cookies={"s": "x"},
        wiki_username="TestUser",
    )
    assert name == "photo_x.jpg"
    kwargs = fake.upload.call_args.kwargs
    assert kwargs["ignore"] is False
    assert kwargs["filename"].startswith("photo_") and kwargs["filename"].endswith(".jpg")
    assert "TestUser" in kwargs["comment"]


def test_existing_file_with_other_content_is_not_overwritten(monkeypatch):
    fake = _fake_upload_site(
        {"result": "Warning", "warnings": {"exists": "photo.jpg"}},
        {"result": "Success"},
    )
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    name = upload_representative_image(
        _image(), page_title="p", task_id="t", wiki_cookies={"s": "1"}, wiki_username="u"
    )
    first, second = (call.kwargs["filename"] for call in fake.upload.call_args_list)
    assert first != second
    assert name == second
    assert all(call.kwargs["ignore"] is False for call in fake.upload.call_args_list)


def test_identical_existing_file_is_reused(monkeypatch):
    fake = _fake_upload_site({"result": "Warning", "warnings": {"nochange": {}}})
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    name = upload_representative_image(
        _image(), page_title="p", task_id="t", wiki_cookies={"s": "1"}, wiki_username="u"
    )
    assert fake.upload.call_count == 1
    assert name == fake.upload.call_args.kwargs["filename"]


def test_duplicate_content_reuses_existing_file(monkeypatch):
    fake = _fake_upload_site({"result": "Warning", "warnings": {"duplicate": ["Old_photo.jpg"]}})
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    name = upload_representative_image(
        _image(), page_title="p", task_id="t", wiki_cookies={"s": "1"}, wiki_username="u"
    )
    assert name == "Old_photo.jpg"


def test_chunked_upload_response_shape_is_understood(monkeypatch):
    # mwclient 분할 업로드(1MiB 초과)는 {"upload": {...}} 전체 응답을 돌려준다
    fake = _fake_upload_site({"upload": {"result": "Success", "filename": "big.jpg"}})
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    name = upload_representative_image(
        _image(), page_title="p", task_id="t", wiki_cookies={"s": "1"}, wiki_username="u"
    )
    assert name == "big.jpg"


def test_bad_filename_warning_retries_with_safe_name(monkeypatch):
    fake = _fake_upload_site(
        {"result": "Warning", "warnings": {"bad-prefix": "DSC"}},
        {"result": "Success"},
    )
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    name = upload_representative_image(
        _image(filename="DSC_0001.jpg"),
        page_title="p",
        task_id="t",
        wiki_cookies={"s": "1"},
        wiki_username="u",
    )
    assert name.startswith("ai_doc_")


def test_deleted_file_warning_is_not_bypassed(monkeypatch):
    fake = _fake_upload_site({"result": "Warning", "warnings": {"was-deleted": "photo.jpg"}})
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    with pytest.raises(WikiPermissionError, match="was-deleted"):
        upload_representative_image(
            _image(), page_title="p", task_id="t", wiki_cookies={"s": "1"}, wiki_username="u"
        )
    assert fake.upload.call_count == 1


def test_upload_without_session_is_skipped():
    assert (
        upload_representative_image(
            {"base64": ""}, page_title="p", task_id="t", wiki_cookies=None, wiki_username=None
        )
        is None
    )
    assert (
        upload_gallery_images(
            [{"base64": ""}], page_title="p", task_id="t", wiki_cookies=None, wiki_username=None
        )
        == []
    )


def test_gallery_upload_continues_after_failure(monkeypatch):
    import mwclient.errors

    fake = _fake_upload_site(mwclient.errors.APIError("x", "fail", {}), {"result": "Success"})
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    images = [
        {"mime": "image/png", "base64": base64.b64encode(b"a").decode()},
        {"mime": "image/png", "base64": base64.b64encode(b"b").decode()},
    ]
    names = upload_gallery_images(
        images, page_title="DAN A4", task_id="t", wiki_cookies={"s": "1"}, wiki_username="u"
    )
    assert len(names) == 1
    assert names[0].startswith("DAN_A4_2_") and names[0].endswith(".png")


# ─── TemplateData ──────────────────────────────────────────────────────────


def test_get_templates_data_batches_and_caches(monkeypatch):
    fake = MagicMock()
    fake.api.return_value = {
        "pages": {
            "1": {
                "title": "Template:인물정보",
                "description": {"ko": "사람"},
                "params": {"이름": {"label": {"en": "Name"}, "required": True}},
            },
            "-1": {"title": "Template:없음", "missing": True},
        }
    }
    monkeypatch.setattr(templatedata, "readonly_site", lambda: fake)

    first = get_templates_data(["인물정보", "없음"])
    second = get_templates_data(["인물정보", "없음"])

    assert first == second
    assert first["없음"] is None
    assert first["인물정보"]["description"] == "사람"
    assert first["인물정보"]["params"]["이름"]["label"] == "Name"
    assert first["인물정보"]["param_order"] == ["이름"]
    fake.api.assert_called_once()
    assert fake.api.call_args.kwargs["titles"] == "Template:인물정보|Template:없음"


def test_get_templates_data_maps_redirects(monkeypatch):
    fake = MagicMock()
    fake.api.return_value = {
        "redirects": [{"from": "Template:Old", "to": "Template:New"}],
        "pages": {"2": {"title": "Template:New", "params": {"a": {}}}},
    }
    monkeypatch.setattr(templatedata, "readonly_site", lambda: fake)
    assert get_templates_data(["Old"])["Old"]["params"]["a"]["type"] == "unknown"


def test_get_templates_data_failure_returns_none(monkeypatch):
    fake = MagicMock()
    fake.api.side_effect = RuntimeError("wiki down")
    monkeypatch.setattr(templatedata, "readonly_site", lambda: fake)
    assert get_templates_data(["X"]) == {"X": None}


# ─── Action API ────────────────────────────────────────────────────────────


class _Response:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_wiki_api_uses_formatversion_2_and_maps_errors():
    session = MagicMock()
    session.get.return_value = _Response({"error": {"code": "badtoken", "info": "Invalid token"}})
    api = WikiApi(session=session)
    with pytest.raises(WikiApiError) as exc_info:
        api.get(action="query")
    assert exc_info.value.code == "badtoken"
    assert not exc_info.value.transient
    assert session.get.call_args.kwargs["params"]["formatversion"] == "2"


def test_wiki_api_network_error_is_unavailable():
    session = MagicMock()
    session.post.side_effect = requests.ConnectionError("refused")
    with pytest.raises(WikiUnavailableError):
        WikiApi(session=session).post(action="login")


def test_get_templates_data_works_without_redis(monkeypatch):
    import redis

    class BrokenRedis:
        def mget(self, *_args):
            raise redis.ConnectionError("no redis")

    fake = MagicMock()
    fake.api.return_value = {"pages": {"1": {"title": "Template:A", "params": {"x": {}}}}}
    monkeypatch.setattr(templatedata, "readonly_site", lambda: fake)
    monkeypatch.setattr(templatedata, "get_redis", lambda: BrokenRedis())
    assert get_templates_data(["A"])["A"]["params"]["x"]["required"] is False


def test_get_templates_data_survives_a_failed_cache_write(monkeypatch):
    import redis

    class ReadOnlyRedis:
        writes = 0

        def mget(self, names):
            return [None] * len(names)

        def pipeline(self):
            return self

        def setex(self, *_args):
            pass

        def execute(self):
            self.writes += 1
            raise redis.ConnectionError("lost during write")

    client, fake = ReadOnlyRedis(), MagicMock()
    fake.api.side_effect = lambda *_a, titles, **_kw: {
        "pages": {
            str(i): {"title": t, "params": {"x": {}}} for i, t in enumerate(titles.split("|"))
        }
    }
    monkeypatch.setattr(templatedata, "readonly_site", lambda: fake)
    monkeypatch.setattr(templatedata, "get_redis", lambda: client)
    names = [f"T{n}" for n in range(60)]
    found = get_templates_data(names)
    assert all(found[name]["params"]["x"]["required"] is False for name in names)
    assert client.writes == 1  # the second batch does not wait on the broken cache again


@pytest.mark.parametrize(
    "internal,public,expected",
    [
        # Internal HTTP with public HTTPS: host and script path both come from the public URL.
        ("http://sffwiki/", "https://sffwiki.org/w", ("https", "sffwiki.org", "/w/")),
        ("http://sffwiki/w/", " https://sffwiki.org/ ", ("https", "sffwiki.org", "/")),
        # No public HTTPS: keep the internal endpoint.
        ("http://wiki/", "http://127.0.0.1:49330/", ("http", "wiki", "/")),
        ("http://wiki/w/", "", ("http", "wiki", "/w/")),
        # HTTPS server URL always wins.
        ("https://internal.test/w/", "https://sffwiki.org/", ("https", "internal.test", "/w/")),
        # Not a wiki root: no host, credentials, or a page address instead of a script path.
        ("http://wiki/", "https:///w/", ("http", "wiki", "/")),
        ("http://wiki/", "https://user:pw@sffwiki.org/", ("http", "wiki", "/")),
        ("http://wiki/", "https://sffwiki.org/index.php/Main", ("http", "wiki", "/")),
        ("http://wiki/", "https://sffwiki.org/?title=Main", ("http", "wiki", "/")),
    ],
)
def test_mwclient_and_action_api_share_one_endpoint(monkeypatch, internal, public, expected):
    from app.integrations.mediawiki.urls import site_parts

    monkeypatch.setattr("app.core.config.settings.MW_SITE_URL", internal)
    monkeypatch.setattr("app.core.config.settings.MW_PUBLIC_URL", public)
    scheme, host, path = site_parts()
    assert (scheme, host, path) == expected
    assert api_url() == f"{scheme}://{host}{path}api.php"


def test_assert_can_edit_notices_a_logout_since_the_site_was_opened():
    fake = MagicMock(logged_in=True)

    def get(*_args, **_kwargs):
        fake.logged_in = False  # mwclient updates this from every userinfo response
        return {"query": {"userinfo": {"rights": ["read", "edit"]}}}

    fake.get.side_effect = get
    with pytest.raises(WikiPermissionError, match="만료"):
        site.assert_can_edit(fake)


# ─── 파일 일괄 확인 ────────────────────────────────────────────────────────


def _file_api(monkeypatch, *, batch_fails=False):
    from app.integrations.mediawiki import fileinfo

    calls = []
    info = {"url": "https://wiki.test/a", "size": 9, "mime": "image/png", "width": 3, "height": 2}

    class Api:
        def __init__(self, **_kwargs):
            pass

        def _query(self, titles):
            calls.append(titles)
            return {
                "query": {
                    "normalized": [{"from": t, "to": t.replace("_", " ")} for t in titles],
                    "pages": [
                        {"title": t.replace("_", " "), "missing": True}
                        if "Gone" in t
                        else {"title": t.replace("_", " "), "imageinfo": [info]}
                        for t in titles
                    ],
                }
            }

        def post(self, *, titles, **_params):
            if batch_fails:
                raise WikiUnavailableError("down")
            return self._query(titles.split("|"))

        def get(self, *, titles, **_params):
            return self._query([titles])

    monkeypatch.setattr(fileinfo, "WikiApi", Api)
    return fileinfo, calls


@pytest.mark.parametrize("batch_fails", [False, True])
def test_verify_wiki_files_matches_single_verification(monkeypatch, batch_fails):
    fileinfo, calls = _file_api(monkeypatch, batch_fails=batch_fails)
    names = ["A_1.png", "Gone.png", "bad/name.png"]
    found = fileinfo.verify_wiki_files(names)
    assert len(calls) == (2 if batch_fails else 1)
    assert found == {name: fileinfo.verify_wiki_file(name) for name in names}
    assert found["A_1.png"]["filename"] == "A 1.png" and found["A_1.png"]["width"] == 3
    assert [found[n]["status"] for n in names] == ["verified", "failed", "failed"]
    assert fileinfo.verify_wiki_files([]) == {}
