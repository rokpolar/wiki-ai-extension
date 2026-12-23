"""The render queue refuses work it cannot take, and summaries compare models with stated dimensions."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
import threading
import time

import pytest

from app.adapters import model_jobs
from app.adapters.converter import ConverterUnavailable, convert_to_glb
from app.adapters.model_jobs import Design, JobStorageUnavailable, RenderQueueFull, enqueue
from app.api import submission_api
from app.config import StudioSettings
from app.domain.models import WikiPageVerification
from app.services.job_diagnostics import job_cleanup_candidates
from app.services.submission_services import SpecDimensions, _spec_dimensions, _summarize_validation
from test_model_submissions import (ADMIN, API, CARD, RENDER_PAYLOAD, SERVICE, auth_client, own_card, pack,
                                    render_ready, scene, upload)

DESIGN = Design(title=CARD, category="gpu", shapes=RENDER_PAYLOAD["shapes"])


@pytest.fixture
def settings(tmp_path):
    return StudioSettings(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "s.db"), STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"), STUDIO_ADMIN_TOKEN="test-token",
        STUDIO_SERVICE_TOKEN="svc-token", STUDIO_RENDER_RATE_LIMIT_PER_MIN=1000,
        STUDIO_UPLOAD_RATE_LIMIT_PER_MIN=1000, STUDIO_RENDER_MAX_QUEUED=3, STUDIO_RENDER_WAIT_SLOTS=2)


@pytest.fixture
def client(settings):
    c, _ = auth_client(settings)
    with c:
        yield c


def job_dirs(root):
    return [path for path in root.iterdir() if path.is_dir()] if root.is_dir() else []


def render(client, **body):
    return client.post(API + "/render", headers=ADMIN, json={**RENDER_PAYLOAD, **body})


# --- admission ----------------------------------------------------------------------------------


def test_concurrent_requests_never_exceed_the_queue(tmp_path):
    barrier = threading.Barrier(24)

    def attempt(_):
        barrier.wait()
        try:
            return enqueue(tmp_path, DESIGN, max_unfinished=5)
        except RenderQueueFull:
            return None

    with ThreadPoolExecutor(24) as pool:
        jobs = [job for job in pool.map(attempt, range(24)) if job]
    assert len(jobs) == 5 == len(job_dirs(tmp_path))
    (jobs[0] / "result.json").write_text('{"status": "failed"}')
    assert enqueue(tmp_path, DESIGN, max_unfinished=5)
    with pytest.raises(RenderQueueFull):
        enqueue(tmp_path, DESIGN, max_unfinished=5)


def test_full_queue_is_refused_until_a_job_finishes(client, settings):
    jobs = [render(client).json()["job_id"] for _ in range(3)]
    refused = render(client)
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) >= 1
    assert refused.json()["detail"]["code"] == "render_queue_full"
    assert "job_id" not in refused.text and len(job_dirs(settings.STUDIO_JOBS_DIR)) == 3
    (settings.STUDIO_JOBS_DIR / jobs[0] / "result.json").write_text('{"status": "failed"}')
    assert render(client).json()["status"] == "queued"


def test_disk_problems_leave_no_job(client, settings, monkeypatch):
    usage = shutil.disk_usage(settings.STUDIO_JOBS_DIR.parent)
    monkeypatch.setattr(model_jobs.shutil, "disk_usage", lambda path: usage._replace(free=1 << 20))
    refused = render(client)
    assert refused.status_code == 503 and refused.json()["detail"]["code"] == "render_storage_unavailable"
    (settings.STUDIO_JOBS_DIR / model_jobs.WORKER_HEARTBEAT).touch()
    with pytest.raises(ConverterUnavailable):
        convert_to_glb(settings, b"solid", ".stl", "gpu")
    monkeypatch.undo()
    assert job_dirs(settings.STUDIO_JOBS_DIR) == []

    write = model_jobs._atomic_write

    def full_disk(path, data, **kwargs):
        if path.name == "design.json":
            raise OSError(28, "No space left on device")
        return write(path, data, **kwargs)

    monkeypatch.setattr(model_jobs, "_atomic_write", full_disk)
    assert render(client).status_code == 503
    assert job_dirs(settings.STUDIO_JOBS_DIR) == []
    with pytest.raises(JobStorageUnavailable):
        enqueue(settings.STUDIO_JOBS_DIR, DESIGN)


def test_worker_only_sees_complete_jobs(tmp_path, monkeypatch):
    write, seen = model_jobs._atomic_write, []

    def observe(path, data, **kwargs):
        seen.append((path.name, len(list(tmp_path.glob("*/design.json")))))
        return write(path, data, **kwargs)

    monkeypatch.setattr(model_jobs, "_atomic_write", observe)
    job = enqueue(tmp_path, DESIGN, meta={"owner": "Member"})
    assert seen == [("meta.json", 0), ("design.json", 0)]
    assert json.loads((job / "meta.json").read_text()) == {"owner": "Member"}


def test_only_some_requests_wait(client, settings, monkeypatch):
    settings_slots, release, waiting = settings.STUDIO_RENDER_WAIT_SLOTS, threading.Event(), threading.Semaphore(0)

    def wait(job, timeout):
        waiting.release()
        assert release.wait(20)
        raise RuntimeError("worker result unreadable")

    monkeypatch.setattr(submission_api, "wait_for_job", wait)

    def blocked(_):
        with pytest.raises(RuntimeError):
            render(client, wait=True)

    with ThreadPoolExecutor(settings_slots) as pool:
        futures = [pool.submit(blocked, i) for i in range(settings_slots)]
        try:
            for _ in range(settings_slots):
                assert waiting.acquire(timeout=20)
            extra = render(client, wait=True).json()
            assert extra["status"] == "queued"
            assert (settings.STUDIO_JOBS_DIR / extra["job_id"] / "design.json").is_file()
        finally:
            release.set()
        for future in futures:
            future.result(20)
    # Slots come back even though waiting failed.
    for job in job_dirs(settings.STUDIO_JOBS_DIR):
        (job / "result.json").write_text('{"status": "failed"}')
    monkeypatch.setattr(submission_api, "wait_for_job", lambda job, timeout: {"status": "failed", "reason": "x"})
    for _ in range(settings_slots + 1):
        done = render(client, wait=True).json()
        assert done["status"] == "failed"
        (settings.STUDIO_JOBS_DIR / done["job_id"] / "result.json").write_text('{"status": "failed"}')


# --- cleanup report -----------------------------------------------------------------------------


def test_cleanup_report_protects_jobs_in_use_and_deletes_nothing(client, settings):
    settings.STUDIO_RENDER_MAX_QUEUED = 100
    own_card(client, "Member")
    published = render_ready(client, settings, SERVICE)
    assert client.post(f"{API}/render/{published}/register", headers=SERVICE).json()["status"] == "approved"
    replaced = render_ready(client, settings, SERVICE, glb=pack(scene()) + b"\0" * 4)
    assert client.post(f"{API}/render/{replaced}/register", headers=SERVICE).json()["status"] == "approved"
    review = render_ready(client, settings, SERVICE, glb=pack(scene()) + b"\0" * 8)
    assert client.post(f"{API}/render/{review}/register", headers=SERVICE,
                       json={"publish": False}).json()["status"] == "pending"
    waiting = render(client).json()["job_id"]
    unused, recent = (render_ready(client, settings, ADMIN) for _ in range(2))
    corrupt = render_ready(client, settings, ADMIN)
    root = settings.STUDIO_JOBS_DIR
    (root / corrupt / "result.json").write_text("{")
    (root / "convert-jobs").mkdir()
    old = time.time() - 40 * 86400
    for job in job_dirs(root):
        if job.name != recent:
            for path in job.iterdir():
                os.utime(path, (old, old))

    before = sorted((path, path.stat().st_mtime_ns) for path in root.rglob("*"))
    report = job_cleanup_candidates(settings, client.adapter.submission_store)
    assert [item["jobId"] for item in report["candidates"]] == [unused]
    assert report["candidateBytes"] == report["candidates"][0]["bytes"] > 0
    assert report["kept"] == {"referenced": 3, "unfinished": 2, "recent": 1} and report["totalJobs"] == 7
    assert waiting not in str(report["candidates"])
    assert sorted((path, path.stat().st_mtime_ns) for path in root.rglob("*")) == before


def test_cleanup_report_needs_the_database(settings, tmp_path):
    from app.adapters.submissions import SubmissionStore

    with pytest.raises(FileNotFoundError):
        job_cleanup_candidates(settings, SubmissionStore(settings))
    assert not (tmp_path / "s.db").exists()


# --- dimensions in the summary ------------------------------------------------------------------


def summary(client, settings, title, category="gpu", glb=None):
    job = render_ready(client, settings, ADMIN, title=title, category=category, glb=glb)
    return client.get(f"{API}/render/{job}", headers=ADMIN).json()["validation"]


def test_summary_warns_about_stated_dimensions_only(client, settings):
    settings.STUDIO_RENDER_MAX_QUEUED = 100
    # The test GPU is about 137 x 40 x 304 mm, the size stated for this card.
    assert summary(client, settings, CARD)["dimensions"]["status"] == "match"

    plain = summary(client, settings, "NVIDIA GeForce RTX 4000 SFF Ada")
    assert plain["dimensions"]["status"] in ("mismatch", "unconfirmed")

    # No page and no stated size.
    unknown = summary(client, settings, "Unlisted Product")
    assert unknown["dimensions"]["status"] == "unconfirmed" and unknown["dimensions"]["specMm"] is None

    # A size measured from the published model is not a statement about the product.
    client.wiki.add("Community Card")
    own = upload(client, "Community Card", headers=ADMIN, autoApprove="true")
    assert own.status_code == 201, own.text
    part = next(p for p in client.get(API + "/catalog").json()["parts"] if p["wikiTitle"] == "Community Card")
    assert part["specs"]["lengthMm"] > 0
    assert summary(client, settings, "Community Card")["dimensions"]["status"] == "unconfirmed"

    client.wiki.down = True
    client.adapter.invalidate_cache(live=True)
    outage = summary(client, settings, CARD)
    assert outage["dimensions"]["status"] == "unknown" and outage["eligible"]


def test_mismatch_warns_without_changing_the_verdict(tmp_path):
    glb = tmp_path / "model.glb"
    glb.write_bytes(pack(scene()))
    plain = _summarize_validation(glb, "gpu")
    compared = _summarize_validation(glb, "gpu", spec=SpecDimensions("known", (137, 200, 40)))
    assert (compared["verdict"], compared["eligible"]) == (plain["verdict"], plain["eligible"])
    assert compared["dimensions"]["status"] == "mismatch" and compared["dimensions"]["errorMm"] == pytest.approx(104)
    assert [issue["id"] for issue in compared["issues"]] == [i["id"] for i in plain["issues"]] + ["spec-dims"]
    assert "dimensions" not in plain


def test_mismatch_still_fails_member_registration(client, settings):
    small = scene()
    small["accessors"][0]["max"] = [0.002, 0.004, 0.1165]
    job = render_ready(client, settings, SERVICE, glb=pack(small))
    validation = client.get(f"{API}/render/{job}", headers=SERVICE).json()["validation"]
    assert validation["dimensions"]["status"] == "mismatch" and validation["eligible"]
    refused = client.post(f"{API}/render/{job}/register", headers=SERVICE)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "glb_validation_failed"


def test_missing_spec_is_unknown_while_the_product_database_is_incomplete():
    page = WikiPageVerification(exists=True, source="mediawiki", wikiTitle="X")
    assert _spec_dimensions(page).status == "unconfirmed"
    page._specs_unavailable = True
    assert _spec_dimensions(page).status == "unknown"
