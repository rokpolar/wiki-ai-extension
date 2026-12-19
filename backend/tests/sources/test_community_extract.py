"""DCInside and generic community post extraction: clean body text, metadata, and ordered images."""

from app.integrations.http import FetchResult
from app.sources import community
from app.sources.readable import extract_readable

DC_URL = "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1816214&page=1"
DC_HTML = """<!DOCTYPE html>
<html lang="ko">
<head><title>타오바오 2.5" 5TB HDD 상세 후기.txt - SFF 마이너 갤러리</title></head>
<body>
<div class="page_head"><h2><a href="/mgallery/board/lists/?id=sff">SFF 갤러리 마이너</a></h2></div>
<div class="sidebar">매니저 SFF매니저 부매니저 홍길동 흥한갤 139위 실시간 베스트 뉴스</div>
<div class="view_content_wrap">
  <h3 class="title ub-word"><span class="title_subject">타오바오 2.5" 5TB HDD 상세 후기.txt</span></h3>
  <span class="gall_writer" data-nick="PreTender" data-uid="meitetsu">PreTender</span>
  <span class="gall_date" title="2026-12-12 13:24:48">2026.12.12</span>
  <div class="writing_view_box">
    <div class="write_div">
      <p><img src="https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=111" alt="0123456789abcdef0123456789abcdef"></p>
      <p><img class="lazy" src="https://nstatic.dcinside.com/dc/m/img/gallview_loading_ori.gif"
              data-original="https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=222" alt="벤치마크"></p>
      <p><img class="written_dccon" src="https://dcimg5.dcinside.com/dccon.php?no=999"></p>
      <div class="og-div"><img src="https://example.com/preview.jpg">외부 미리보기</div>
      <p>첫 번째 문단입니다.<br>실제 사용 시간은 <b>18시간</b>(<code>ST5000LM000</code>)입니다.</p>
      <p>결론적으로 반품 없이 쭉 쓸 예정입니다.</p>
    </div>
  </div>
  <div class="appending_file_box">
    <a href="javascript:;">본문 이미지 다운로드</a>
    <a href="https://image.dcinside.com/download.php?no=aaa&f_no=first.png">first.png</a>
  </div>
</div>
<div class="bottom_news">실시간 연예 뉴스 스팸 텍스트</div>
</body>
</html>"""


def test_dcinside_url_detection():
    assert community.is_dcinside_url(DC_URL)
    assert community.is_dcinside_url("https://gall.dcinside.com/board/view/?id=pc&no=123")
    assert community.is_dcinside_url("https://gall.dcinside.com/mini/board/view/?id=foo&no=5")
    assert community.is_dcinside_url("https://m.dcinside.com/board/sff/1816214")
    assert not community.is_dcinside_url("https://gall.dcinside.com/mgallery/board/lists/?id=sff")
    assert not community.is_dcinside_url("https://example.com/board/view/?id=sff&no=1")


def test_dcinside_extract_readable_returns_clean_post_and_ordered_images():
    out = extract_readable(DC_HTML, DC_URL)
    assert out["title"] == '타오바오 2.5" 5TB HDD 상세 후기.txt'
    assert out["post"] == {
        "site": "dcinside",
        "post_title": '타오바오 2.5" 5TB HDD 상세 후기.txt',
        "author": "PreTender",
        "published_at": "2026-12-12 13:24:48",
        "gallery": "SFF 갤러리 마이너",
        "gallery_id": "sff",
    }
    assert "매니저" not in out["text"]
    assert "실시간 연예 뉴스" not in out["text"]
    assert "외부 미리보기" not in out["text"]
    assert "실제 사용 시간은 18시간(ST5000LM000)입니다." in out["text"]
    assert "결론적으로 반품 없이 쭉 쓸 예정입니다." in out["text"]
    assert out["image_count"] == 2
    assert out["images"] == [
        {
            "image_url": "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=111",
            "alt": "",
        },
        {
            "image_url": "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=222",
            "alt": "벤치마크",
        },
    ]


def test_dcinside_falls_back_to_appending_file_box_when_body_has_no_inline_images():
    html = """<html><body>
    <span class="title_subject">첨부 전용 글</span>
    <div class="write_div"><p>본문 텍스트만 있습니다.</p></div>
    <div class="appending_file_box">
      <a href="https://image.dcinside.com/download.php?no=1&f_no=photo1.jpg">photo1.jpg</a>
      <a href="https://image.dcinside.com/download.php?no=2&f_no=manual.pdf">manual.pdf</a>
    </div>
    </body></html>"""
    post = community.extract_dcinside_post(html, DC_URL)
    assert post is not None
    assert [img["image_url"] for img in post["images"]] == [
        "https://image.dcinside.com/download.php?no=1&f_no=photo1.jpg"
    ]


def test_generic_post_images_filters_chrome_icons_and_small_avatars():
    html = """<html><body>
    <header><img src="/img/logo.png" class="logo"></header>
    <article>
      <img src="/img/avatar.png" class="user-avatar" width="32" height="32">
      <img data-src="https://cdn.example/photo1.jpg" src="/img/placeholder.gif" alt="실물">
      <img src="https://cdn.example/photo2.png" alt="내부">
      <img src="https://cdn.example/icon.svg">
    </article>
    <footer><img src="/img/footer-banner.jpg"></footer>
    </body></html>"""
    imgs = community.extract_post_images(html, "https://blog.example/post/1")
    assert [img["image_url"] for img in imgs] == [
        "https://cdn.example/photo1.jpg",
        "https://cdn.example/photo2.png",
    ]


def test_fetch_post_images_reads_via_source_cache(monkeypatch):
    from app.sources import cache

    monkeypatch.setattr(
        cache,
        "cached_fetch",
        lambda url: FetchResult(url, 200, {"content-type": "text/html"}, DC_HTML.encode()),
    )
    images, err = community.fetch_post_images(DC_URL)
    assert err is None
    assert [img["image_url"] for img in images] == [
        "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=111",
        "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=222",
    ]
