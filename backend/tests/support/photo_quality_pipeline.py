"""Shared photo quality pipeline test support."""

import json
from pathlib import Path

import app.images.acquisition as photo_acquisition
import app.images.jobs as photo_jobs
from app.images import candidates as images
from app.storage.pipeline import connect

CASES = json.loads(
    (Path(__file__).parents[1] / "fixtures/photo_acquisition/observed_defects.json").read_text()
)["cases"]


GOOD = "https://cdn.example/exact.png"


def job(identity=None):
    identity = identity or {"model": "Unit 750", "model_number": "U-750"}
    with connect() as conn:
        jid = photo_jobs._insert_job(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:1",
            product_id="psu:maker:unit750",
            title="Unit 750",
            page_id=1,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (json.dumps({"identity": identity, "candidates": []}), jid),
        )
    return jid


def run_html(html, monkeypatch, fetch, identity=None):
    identity = identity or {"model": "Unit 750", "model_number": "U-750"}
    monkeypatch.setattr(images, "fetch", fetch)
    return photo_acquisition.acquire(
        job(identity),
        [{"url": "https://maker.example/product", "kind": "official_page"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": html},
        identity=identity,
    )


def licensed_image(url=GOOD):
    return (
        f'<article><img data-src="{url}" alt="U-750"><p>U-750 Photo by Maker</p>'
        '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>'
    )
