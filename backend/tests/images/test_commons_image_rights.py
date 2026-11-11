"""Commons grants use the File item's original, author and licence metadata only."""

from app.images import rights as image_rights
from app.integrations.http import FetchResult

PAGE = "https://commons.wikimedia.org/wiki/File:CPU_Test.jpg"
IMAGE = "https://upload.wikimedia.org/wikipedia/commons/c/cd/CPU%40Test.jpg"
ZERO = "https://creativecommons.org/publicdomain/zero/1.0/"
DEED = ZERO + "deed.en"


def record(**changes):
    return {
        "source_page_url": PAGE,
        "image_url": IMAGE,
        "rights_holder": "FritzchensFritz",
        "reuse_basis_type": "public_domain",
        "license_name": "CC0 Public Domain",
        "license_url": ZERO,
        **changes,
    }


def page(
    *,
    image=IMAGE,
    holder="FritzchensFritz",
    license_url=DEED,
    license_text="CC0 1.0 Universal Public Domain Dedication",
    metadata=True,
    footer="",
):
    item = f"""<div id="mw-content-text"><div id="file" class="fullImageLink">
      <a href="{image}"><img src="https://thumb.wikimedia.org/thumbnail.jpg"></a></div>"""
    if metadata:
        item += f"""<table><tr><td id="fileinfotpl_aut">Author</td><td>{holder}</td></tr></table>
        <h2>Licensing</h2><table class="licensetpl"><tr><td>
        This file is made available under <a href="{license_url}">{license_text}</a>.
        </td></tr></table>"""
    return item + "</div>" + footer


def assess(monkeypatch, html=None, **changes):
    r = record(**changes)
    monkeypatch.setattr(
        image_rights,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {}, (html or page()).encode()),
    )
    return image_rights.assess_rights(r)["rights_status"]


def test_commons_cc0_separate_sections_and_deed_url_verify(monkeypatch):
    assert assess(monkeypatch) == "verified"


def test_original_percent_encoding_and_tracking_are_normalized_without_hash_loss(monkeypatch):
    assert (
        assess(monkeypatch, page(image=IMAGE.replace("%40", "@") + "?utm_content=original"))
        == "verified"
    )
    assert assess(monkeypatch, page(image=IMAGE.replace("/c/cd/", "/d/dc/"))) == "needs_review"


def test_different_image_or_thumbnail_never_inherits_grant(monkeypatch):
    assert (
        assess(monkeypatch, page(image=IMAGE.replace("CPU%40Test", "OtherCPU"))) == "needs_review"
    )
    assert (
        assess(monkeypatch, image_url="https://thumb.wikimedia.org/thumbnail.jpg") == "needs_review"
    )


def test_wrong_holder_does_not_match_substring(monkeypatch):
    assert assess(monkeypatch, rights_holder="Fritz") == "needs_review"
    assert assess(monkeypatch, page(holder="Another Author")) == "needs_review"


def test_footer_only_and_unscoped_site_license_never_verify(monkeypatch):
    footer = f'<footer>FritzchensFritz <a href="{DEED}">CC0 Public Domain</a></footer>'
    assert assess(monkeypatch, page(metadata=False, footer=footer)) == "needs_review"
    # A licence-looking footer is still excluded from the file's item metadata.
    footer = f'<footer><table class="licensetpl"><tr><td><a href="{DEED}">CC0 Public Domain</a></td></tr></table></footer>'
    html = page(metadata=False).replace(
        "</div>",
        f'<table><tr><td id="fileinfotpl_aut">Author</td><td>FritzchensFritz</td></tr></table>{footer}</div>',
    )
    assert assess(monkeypatch, html) == "needs_review"


def test_noncommercial_or_wrong_license_rejected(monkeypatch):
    assert (
        assess(
            monkeypatch,
            page(
                license_url="https://creativecommons.org/licenses/by-nc/4.0/",
                license_text="CC BY-NC 4.0",
            ),
        )
        == "needs_review"
    )
    assert (
        assess(monkeypatch, license_url="https://creativecommons.org/publicdomain/mark/1.0/")
        == "needs_review"
    )
    assert assess(monkeypatch, license_name="CC BY 4.0") == "needs_review"
    assert (
        assess(monkeypatch, page(license_text="CC0 Public Domain; non-commercial use only"))
        == "needs_review"
    )


def test_commons_path_does_not_expand_generic_site_or_other_namespace(monkeypatch):
    assert (
        assess(monkeypatch, source_page_url="https://example.com/wiki/File:CPU_Test.jpg")
        == "needs_review"
    )
    assert (
        assess(monkeypatch, source_page_url="https://commons.wikimedia.org/wiki/User:Example")
        == "needs_review"
    )


def test_redirect_to_non_commons_does_not_keep_commons_grant(monkeypatch):
    monkeypatch.setattr(
        image_rights,
        "fetch",
        lambda url, **kw: FetchResult(
            "https://example.com/wiki/File:CPU_Test.jpg", 200, {}, page().encode()
        ),
    )
    assert image_rights.assess_rights(record())["rights_status"] == "needs_review"


def test_footer_div_inside_content_and_bad_ports_are_not_trusted(monkeypatch):
    html = (
        page()
        .replace('<table class="licensetpl">', '<div id="footer"><table class="licensetpl">')
        .replace("</table></div>", "</table></div></div>")
    )
    assert assess(monkeypatch, html) == "needs_review"
    assert (
        assess(monkeypatch, license_url="https://creativecommons.org:bad/publicdomain/zero/1.0/")
        == "needs_review"
    )
