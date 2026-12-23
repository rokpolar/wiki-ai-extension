"""Approvals run side by side, uploads have a time budget, and connections are closed."""

from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from app.adapters import case_appearance, glb_optimizer, r2
from app.adapters.case_appearance import CaseAppearanceExtractor
from app.adapters.submissions import ActiveRevisionChanged, SubmissionConflict, SubmissionStore
from app.config import StudioSettings
from app.domain import compatibility
from app.domain.glb_validator import validate_glb_bytes
from app.domain.models import CompatibilityRequest, GlbOptimization
from app.adapters.sffwiki_adapter import SffwikiAdapter
from test_model_submissions import CARD, pack, scene

APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture
def settings(tmp_path):
    return StudioSettings(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "s.db"), STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"), STUDIO_APPROVAL_PREVIEW_TIMEOUT_SEC=0)


@pytest.fixture
def store(settings):
    return SubmissionStore(settings)


def submit(store, title=CARD, extra=0, **fields):
    data = pack(scene()) + b"\0" * extra
    return store.create_submission(
        data, fileName="card.glb", category="gpu", wikiTitle=title, wikiUrl="https://sffwiki.org/x", author="A",
        validation=validate_glb_bytes(data, "gpu"), **fields).id


class Slow:
    """An optimizer that blocks until released, recording how many run at once."""

    def __init__(self):
        self.running, self.peak, self.calls = 0, 0, 0
        self.lock, self.started, self.release = threading.Lock(), threading.Semaphore(0), threading.Event()

    def __call__(self, data, category):
        with self.lock:
            self.calls += 1
            self.running += 1
            self.peak = max(self.peak, self.running)
        self.started.release()
        assert self.release.wait(20)
        with self.lock:
            self.running -= 1
        return data, GlbOptimization(optimized=False, method="original", originalBytes=1, finalBytes=1)


@pytest.fixture
def slow(monkeypatch):
    optimizer = Slow()
    monkeypatch.setattr(glb_optimizer, "optimize_glb", optimizer)
    yield optimizer
    optimizer.release.set()


# --- approvals ----------------------------------------------------------------------------------


def test_slow_approval_blocks_nothing_else(store, slow):
    ids = [submit(store, f"Card {i}") for i in range(4)]
    draft = submit(store, "Draft", initial_status="draft")
    with ThreadPoolExecutor(4) as pool:
        approvals = [pool.submit(store.approve_submission, sub) for sub in ids[:3]]
        try:
            assert slow.started.acquire(timeout=20) and slow.started.acquire(timeout=20)
            started = time.monotonic()
            assert store.reject_submission(ids[3]).status == "rejected"
            assert store.promote_draft_to_pending(draft).status == "pending"
            assert time.monotonic() - started < 10
            assert not slow.started.acquire(timeout=0.2)  # the third waits for a slot
        finally:
            slow.release.set()
        assert [future.result(20).status for future in approvals] == ["approved"] * 3
    assert slow.peak == 2
    assert store._submission_locks._entries == {}


def test_one_submission_is_reviewed_once(store, slow):
    sub = submit(store)
    with ThreadPoolExecutor(3) as pool:
        futures = [pool.submit(store.approve_submission, sub) for _ in range(2)]
        assert slow.started.acquire(timeout=20)
        futures.append(pool.submit(store.reject_submission, sub))
        slow.release.set()
        outcomes = [future.exception(20) for future in futures]
    assert [type(error) for error in outcomes if error] == [SubmissionConflict] * 2 and slow.calls == 1
    assert len(store.list_revisions("nvidia-geforce-rtx-5090-founders-edition")) == 1


def test_competing_approvals_of_one_model(store, slow, caplog):
    first, second = submit(store), submit(store, extra=4)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(store.approve_submission, sub, part_id="card", expected_active=0)
                   for sub in (first, second)]
        # Both pass the first check, so only the final transaction can tell them apart.
        assert slow.started.acquire(timeout=20) and slow.started.acquire(timeout=20)
        with caplog.at_level(logging.WARNING):
            slow.release.set()
            outcomes = [future.exception(20) for future in futures]
    assert sorted(type(error).__name__ for error in outcomes) == ["ActiveRevisionChanged", "NoneType"]
    loser = (first, second)[[bool(error) for error in outcomes].index(True)]
    assert store.get_submission(loser).status == "pending"
    assert len(store.list_revisions("card")) == 1
    # Its files are reported and kept, including the original under review.
    kept = list((store.root / "approved").glob(f"{loser}_*.glb"))
    assert len(kept) == 1 and kept[0].name in caplog.text and loser in caplog.text
    assert (store.root / "pending" / f"{loser}.glb").is_file()

    calls = slow.calls
    with pytest.raises(ActiveRevisionChanged):
        store.approve_submission(loser, part_id="card", expected_active=0)
    assert slow.calls == calls  # known to be stale before any slow work


# --- object storage -----------------------------------------------------------------------------


@pytest.fixture
def bucket(settings, monkeypatch):
    settings.STUDIO_R2_ACCOUNT, settings.STUDIO_R2_BUCKET = "b" * 32, "test"
    fake = SimpleNamespace(created=[], puts=[], config=None, delay=threading.Event(), block=False)

    def put_object(**kwargs):
        fake.puts.append(kwargs["Key"])
        if fake.block:
            fake.delay.wait(20)

    def client(*args, **kwargs):
        fake.created.append(kwargs["endpoint_url"])
        fake.config = kwargs["config"]
        return SimpleNamespace(put_object=put_object)

    class Failure(Exception):
        pass

    monkeypatch.setattr(r2, "_clients", {})
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "botocore.config", SimpleNamespace(Config=lambda **kwargs: kwargs))
    monkeypatch.setitem(sys.modules, "botocore.exceptions", SimpleNamespace(BotoCoreError=Failure, ClientError=Failure))
    yield fake
    fake.delay.set()


def test_storage_client_is_shared_per_endpoint(settings, bucket):
    with ThreadPoolExecutor(8) as pool:
        urls = list(pool.map(lambda i: r2.upload(settings, f"{i}.glb", b"x"), range(8)))
    assert len(bucket.created) == 1 and len(set(urls)) == 8
    assert bucket.config["retries"] == {"total_max_attempts": 2}
    r2.upload(settings.model_copy(update={"STUDIO_R2_ACCOUNT": "c" * 32}), "a.glb", b"x")
    assert len(bucket.created) == 2


def test_uploads_stop_at_the_budget(settings, store, bucket, monkeypatch, caplog):
    monkeypatch.setattr(r2, "UPLOAD_BUDGET_SEC", 0.3)
    bucket.block = True
    sub = submit(store, previewThumbnail="data:image/webp;base64,UklGRgQAAABXRUJQ")
    started = time.monotonic()
    with caplog.at_level(logging.WARNING), pytest.raises(ConnectionError):
        store.approve_submission(sub)
    assert time.monotonic() - started < 5
    assert len(bucket.puts) == 1  # the budget covers all files together
    assert store.get_submission(sub).status == "pending" and f"{sub}_" in caplog.text
    with pytest.raises(ConnectionError):
        r2.upload(settings, "late.glb", b"x", deadline=time.monotonic() - 1)
    assert len(bucket.puts) == 1

    bucket.block = False
    bucket.delay.set()
    assert store.approve_submission(sub).publishedGlbUrl.startswith("https://models.sffwiki.org/community/")


# --- appearance cache ---------------------------------------------------------------------------


def test_appearance_cache_closes_connections_and_rolls_back(tmp_path, monkeypatch):
    opened = []

    class Tracked(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

    connect = sqlite3.connect

    def tracked(*args, **kwargs):
        opened.append(connect(*args, factory=Tracked, **kwargs))
        return opened[-1]

    monkeypatch.setattr(case_appearance.sqlite3, "connect", tracked)
    cache = CaseAppearanceExtractor(tmp_path / "a.db", llm_enabled=False)
    profile = case_appearance.extract_appearance_rules("x", "X", "블랙", "")
    cache._put_cached("x", "1", profile)
    assert cache._get_cached("x", "1") is not None
    with pytest.raises(RuntimeError):
        with cache._connection() as db:
            db.execute("DELETE FROM case_appearance_cache")
            raise RuntimeError
    assert cache._get_cached("x", "1") is not None
    assert len(opened) == 5 and all(db.closed for db in opened)


# --- compatibility ------------------------------------------------------------------------------


def check(settings, case_update, **specs):
    catalog = SffwikiAdapter(settings).get_catalog()
    case = next(c for c in catalog.cases if c.id == "dan-a4-h2o").model_copy(deep=True)
    for name, value in case_update.items():
        setattr(case, name, value)
    parts = {p.id: p for p in catalog.parts}
    cooler = next(p for p in catalog.parts if p.specs.coolerStyle == "aio").model_copy(deep=True)
    gpu = next(p for p in catalog.parts if p.category == "gpu" and p.specs.widthMm).model_copy(deep=True)
    fan = next(p for p in catalog.parts if p.category == "fan_top" and p.specs.fanSizeMm == 120).model_copy(deep=True)
    cooler.specs = cooler.specs.model_copy(update=dict(
        heightMm=52, radiatorSizeMm=240, radiatorThicknessMm=27, fanThicknessMm=specs.get("cooler_fan")))
    fan.specs = fan.specs.model_copy(update=dict(fanThicknessMm=specs.get("top_fan", 25)))
    gpu.specs = gpu.specs.model_copy(update=dict(widthMm=140, heightMm=40, slots=2))
    parts |= {part.id: part for part in (cooler, gpu, fan)}
    request = CompatibilityRequest.model_validate({
        "caseId": case.id, "selection": {"cooler": cooler.id, "gpu": gpu.id, "fan_top": fan.id}})
    return [message.model_dump() for message in compatibility.evaluate(request, case, parts).notices]


@pytest.mark.parametrize("cooler_fan,used,hint", [(15, 15, "초슬림 라디에이터"), (30, 30, "슬림 팬"), (None, 25, "슬림 팬")])
def test_radiator_message_uses_the_fan_it_adds_up(settings, cooler_fan, used, hint):
    text = str(check(settings, {"maxRadiatorStackMm": 40, "radSupportMm": [240]}, cooler_fan=cooler_fan))
    assert f"라디 27mm + 팬 {used}mm = {27 + used}mm > " in text and hint in text
    text = str(check(settings, {"maxRadiatorStackMm": 60, "radSupportMm": [240]}, cooler_fan=cooler_fan))
    assert f"(27+{used} / 60mm)" in text


@pytest.mark.parametrize("limits,limit", [
    ({"tallGpuThresholdMm": 131, "tallGpuPenaltyMm": 10}, 35), ({"tallGpuThresholdMm": 131}, None),
    ({"tallGpuPenaltyMm": 10}, None), ({}, None)])
def test_partial_tall_gpu_limits(settings, limits, limit):
    text = str(check(settings, {"specs": {"combinedCoolerGpuMm": 97, **limits}, "maxGpuThicknessMm": 45}))
    assert (f"(40mm > {limit}mm)" in text) if limit else ("40mm > " not in text)


# --- render threads -----------------------------------------------------------------------------


@pytest.mark.parametrize("script", ["render_model.py", "render_glb_preview.py"])
@pytest.mark.parametrize("wanted,threads", [("2", 2), (None, 4), ("99", 6), ("0", 1)])
def test_blender_scripts_share_the_thread_limit(script, wanted, threads, monkeypatch):
    """Runs only the thread setup, since the scripts themselves need Blender."""
    source = (APP / script).read_text()
    start = source.index('scene.render.threads_mode = "FIXED"')
    end = source.index("\n", source.index("scene.render.threads = "))
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(6)), raising=False)
    monkeypatch.delenv("STUDIO_RENDER_THREADS", raising=False)
    if wanted:
        monkeypatch.setenv("STUDIO_RENDER_THREADS", wanted)
    scene_ = SimpleNamespace(render=SimpleNamespace())
    exec(source[start:end], {"scene": scene_, "os": os})
    assert scene_.render.threads_mode == "FIXED" and scene_.render.threads == threads
    assert "\nimport os\n" in source and source.index("scene.render.threads = ") < source.index("render.render(")
