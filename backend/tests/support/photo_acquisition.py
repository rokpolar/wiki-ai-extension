"""Shared photo acquisition test support."""

import asyncio

import app.core.hashing as photo_hashing
import app.images.acquisition as photo_acquisition
import app.images.judgment as photo_judgment
from app.documents import candidates, pipeline
from app.integrations.mediawiki.revisions import PageSnapshot
from app.publication import engine as publication_engine
from tests.support.draft_publication import PRINCIPAL
from tests.support.fake_wiki import make_support_photo_acquisition_wiki
from tests.support.photo_dependencies import patch_photo_dependency

CPU = dict(
    category="cpu",
    manufacturer="Intel",
    model="Core i5-12400",
    model_number="i5-12400",
    product_id="cpu:intel:i5-12400",
)


TEXT = "{{CPU|이름=Intel Core i5-12400|제조사=Intel|코어/스레드=6 코어 / 12 스레드|소켓 규격=LGA1700}}\n== 개요 ==\n사용자가 제공한 CPU 설명이다.\n== 각주 ==\n<references />"


SOURCES = [
    dict(
        source_id="u1",
        kind="user_provided",
        evidence="사용자가 제공한 모델, 사양과 설명",
        targets=["document"],
    )
]


LICENSED_HTML = """<article><img src="https://cdn.example/i5-12400.png"><p>Intel i5-12400 Photo by Intel</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""


VERIFIED = {
    "observed_file_status": "verified",
    "filename": "i5-12400.png",
    "url": "https://wiki.test/images/i5-12400.png",
    "caption": "i5-12400",
    "models": ["i5-12400"],
    "html": LICENSED_HTML,
    "source_page_url": "https://maker.example/i5-12400",
    "image_url": "https://cdn.example/i5-12400.png",
    "page_text": "Intel i5-12400 Photo by Intel CC BY 4.0",
    "links": ["https://creativecommons.org/licenses/by/4.0/"],
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "license_name": "CC BY 4.0",
    "reuse_basis": "CC BY 4.0",
    "attribution_text": "Photo by Intel",
    "rights_holder": "Intel",
    "reuse_basis_type": "creative_commons",
    "sha256": "a" * 64,
    "transient": False,
}


def _bytes(url):
    return b"png", {
        "sha256": "b" * 64,
        "mime": "image/png",
        "width": 200,
        "height": 200,
        "status": "validated",
    }


Wiki = make_support_photo_acquisition_wiki(PageSnapshot)


def setup_photo_wiki(monkeypatch):
    wiki = Wiki()
    monkeypatch.setattr(pipeline, "get_page_snapshot", wiki.snapshot)
    monkeypatch.setattr(
        pipeline, "preview", lambda *a, **k: {"rendered_html": "preview", "diff_html": ""}
    )
    monkeypatch.setattr(
        candidates, "get_template_data", lambda *a: {"params": {"사진": {"type": "wiki-file-name"}}}
    )
    monkeypatch.setattr(
        candidates, "verify_wiki_file", lambda name: {"status": "verified", "filename": name}
    )
    monkeypatch.setattr(publication_engine, "create_page", wiki.create)
    monkeypatch.setattr(publication_engine, "update_page", wiki.update)
    return wiki


def _publish(wiki, text=TEXT, product=CPU):
    prepared = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "run", "publish", product=product
    )
    checked = pipeline.validate(
        PRINCIPAL, {}, "", text, preparation_id=prepared["preparation_id"], sources=SOURCES
    )
    if not checked["ready"]:
        raise AssertionError(
            {
                "outcome": checked.get("outcome"),
                "error_code": checked.get("error_code"),
                "errors": checked.get("errors"),
                "questions": checked.get("questions"),
            }
        )
    result = asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            prepared["preparation_id"],
            "publish",
            "key-1",
            checked["wikitext"],
            checked["candidate_hash"],
            sources=SOURCES,
        )
    )
    return prepared, checked, result


def _acquire_images(monkeypatch, prepared, names):
    """Only job aggregation is under test, so each image's verdict comes from its file name."""

    def judge(identity, observed):
        rejected = "other" in observed["image_url"]
        return {
            "match_status": "rejected" if rejected else "needs_review",
            "failure_reason": "model_mismatch" if rejected else "",
            "evidence": "",
        }

    def distinct_bytes(url):
        content, info = _bytes(url)
        return content, {**info, "sha256": photo_hashing.digest(url)}

    patch_photo_dependency(monkeypatch, "judge_product_match", judge)
    images = "".join(f'<img src="https://cdn.example/{name}.png">' for name in names)
    return photo_acquisition.acquire(
        prepared["image_job_id"],
        [{"url": "https://maker.example/a", "kind": "official_page", "verified": True}],
        fetcher=lambda url: {"url": url, "status": 200, "text": f"<article>{images}</article>"},
        identity={**photo_judgment.identity_from(CPU), "manufacturer": "Intel"},
        upload=False,
        image_fetcher=distinct_bytes,
    )
