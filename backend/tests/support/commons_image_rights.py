"""Shared commons image rights test support."""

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
