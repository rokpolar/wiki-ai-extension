import json

import pytest

import app.images.acquisition as photo_acquisition
import app.images.backfill_view as photo_backfill_view
import app.images.jobs as photo_jobs
from app.core.config import settings
from app.core.principal import DraftPrincipal
from app.images.management import job_detail, list_jobs, pipeline_metrics
from app.images.sources import ADAPTERS
from app.images.sources import source_candidates as extract_image_candidates
from app.storage.db import connect
from tests.support.photo_quality_pipeline import job, licensed_image

P = DraftPrincipal("alice", "w", 1, "a")


def test_all_manufacturers_have_generic_extraction_without_browser():
    for host in [
        "corsair.com",
        "lian-li.com",
        "seasonic.com",
        "silverstonetek.com",
        "coolermaster.com",
        "fsplifestyle.com",
        "evga.com",
        "thermaltake.com",
        "phanteks.com",
        "nzxt.com",
        "asrock.com",
        "antec.com",
    ]:
        rows = extract_image_candidates(
            '<img data-src="/product.png">', "https://" + host + "/", {}
        )
        assert len(rows) == 1
        assert rows[0]["rights_holder"] == ""
        assert rows[0]["reuse_basis_type"] == "unknown"


def test_gallery_adapter_and_extensionless_original_remain_candidates():
    html = '<div class="product-gallery"><img src="/thumb.jpg" data-zoom-image="/original?id=1"></div><img src="/other.png">'
    rows = extract_image_candidates(html, "https://seasonic.com/", {})
    assert len(rows) == 3
    assert rows[0]["gallery_original"]
    assert {r["image_url"] for r in rows} >= {"https://seasonic.com/original?id=1"}
    assert not any(
        adapter.supports("https://seasonic.com.attacker.example/") for adapter in ADAPTERS
    )


def test_read_only_missing_database_is_not_created(tmp_path, monkeypatch):
    path = tmp_path / "absent.db"
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(path))
    empty = list_jobs(P)
    assert empty["total"] == 0
    assert empty["metrics"]["total_jobs"] == 0
    assert pipeline_metrics(P)["average_acquisition_requests"] is None
    assert not path.exists()


def test_72_jobs_paginate_without_leaking_other_accounts():
    with connect() as conn:
        for n in range(72):
            photo_jobs.insert_job_row(
                conn,
                account_id="a",
                wiki_id="w",
                owner="alice",
                key=f"page:{n+1}",
                product_id=f"psu:maker:{n}",
                title=f"Unit {n}",
                page_id=n + 1,
                review=0,
                created_at=1,
            )
        photo_jobs.insert_job_row(
            conn,
            account_id="other",
            wiki_id="w",
            owner="alice",
            key="page:99",
            product_id="private",
            title="Private",
            page_id=99,
            review=0,
            created_at=1,
        )
    pages = [list_jobs(P, limit=20, offset=i) for i in range(0, 72, 20)]
    assert all(p["total"] == 72 for p in pages)
    assert all(p["metrics"]["total_jobs"] == 72 for p in pages)
    filtered = list_jobs(P, filters={"product_name": "Unit 1"}, limit=1)
    assert filtered["total"] < 72 and len(filtered["items"]) == 1
    assert filtered["metrics"]["total_jobs"] == 72
    items = [row for p in pages for row in p["items"]]
    assert len({r["job_id"] for r in items}) == 72
    assert "Private" not in json.dumps(pages)
    assert pipeline_metrics(P)["total_jobs"] == 72
    with pytest.raises(ValueError):
        job_detail(DraftPrincipal("bob", "w", 2, "b"), items[0]["job_id"])


def test_discovered_candidates_are_visible_only_in_their_own_job():
    jid = job()
    photo_acquisition.acquire(
        jid,
        [{"url": "https://maker.example/a"}],
        fetcher=lambda url: {"text": licensed_image()},
        identity={"model_number": "U-750"},
        image_fetcher=lambda url: (
            b"png",
            {
                "status": "validated",
                "sha256": "a" * 64,
                "file_validation": {"result": "valid_image", "checked_at": 50},
            },
        ),
    )
    detail = job_detail(P, jid)
    assert detail["candidates"]
    assert not detail["administrator_approved"]
    assert photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")["items"][0]["candidates"]
    assert (
        list_jobs(P, filters={"quality_status": "valid_image", "verified_after": 40})["total"] == 1
    )
    assert pipeline_metrics(P)["candidate_discovery"]["rate"] == 1
    real_id = detail["candidates"][0]["candidate_id"]
    with connect() as conn:
        value = json.loads(
            conn.execute("SELECT selected_json FROM image_jobs WHERE job_id=?", (jid,)).fetchone()[
                0
            ]
        )
        other = photo_jobs.insert_job_row(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="title:Unit 750",
            product_id="psu:maker:unit750",
            title="Unit 750",
            page_id=2,
            review=0,
            created_at=2.0,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (json.dumps({**value, "candidates": [{**value["candidates"][0]}]}), other),
        )
        value["candidates"][0]["candidate_id"] = "discovered_foreign"
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?", (json.dumps(value), jid)
        )
    assert [c["candidate_id"] for c in job_detail(P, jid)["candidates"]] == [real_id]
    assert job_detail(P, other)["candidates"] == []


def test_filters_are_validated():
    with pytest.raises(ValueError):
        list_jobs(P, filters={"raw_sql": "anything"})
    with pytest.raises(ValueError):
        list_jobs(P, limit=0)
