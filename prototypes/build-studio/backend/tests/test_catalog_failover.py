"""One failing Filter group never replaces the healthy rest of the catalog, and overlays are cached."""

from urllib.parse import unquote

import pytest

from app.adapters import submissions
from app.adapters.sffwiki_adapter import SffwikiAdapter
from app.adapters.sffwiki_parser import TEMPLATE_CATEGORY
from app.adapters.submissions import SubmissionStore
from app.config import StudioSettings
from test_model_submissions import ADMIN, API, BROWSER, auth_client
from test_studio_revisions import COOLER, COOLER_ID, detail, rollback, send
from test_studio_tokens import ALICE

GROUPS = ("Case", *TEMPLATE_CATEGORY)
CASE = "FormD T1 V2.1"


class Filter:
    def __init__(self):
        self.rows = {
            "Case": [{"title": CASE, "colorText": "", "색상": "블랙, Jade"}],
            "GPU": [{"title": "Live GPU", "크기": "290mm"}],
            "CPU쿨러": [{"title": "Live Cooler", "높이": "50mm"}],
            "Motherboard": [{"title": "Live Board", "사이즈": "Mini-ITX"}],
            "PSU": [{"title": "Live PSU", "폼팩터": "SFX"}],
            "DRAM": [{"title": "Live RAM"}],
            "Fan": [{"title": "Live Fan", "팬 크기": "120mm"}],
        }
        self.broken = {}
        self.calls = 0

    def get(self, url):
        self.calls += 1
        group = unquote(url.rsplit("/", 1)[-1])
        if group in self.broken:
            failure = self.broken[group]
            if isinstance(failure, Exception):
                raise failure
            return failure
        return {"items": self.rows[group]}


@pytest.fixture
def live(tmp_path):
    source = Filter()
    source.now = [0.0]
    source.adapter = SffwikiAdapter(
        StudioSettings(_env_file=None, SFFWIKI_FILTER_API_URL="https://filter.example",
                       STUDIO_DB_PATH=str(tmp_path / "s.db"), STUDIO_CATALOG_MAX_STALE_SEC=1000),
        http_get=source.get, clock=lambda: source.now[0])
    return source


LIVE_IDS = {"GPU": "live-gpu", "CPU쿨러": "live-cooler", "Motherboard": "live-board", "PSU": "live-psu",
            "DRAM": "live-ram", "Fan": "live-fan"}


def present(live):
    """Groups whose live record is in the catalog."""
    catalog = live.adapter.get_catalog()
    ids = {part.id for part in catalog.parts}
    finishes = next(case for case in catalog.cases if case.name and case.id == "formd-t1").finishes
    return {group for group, part_id in LIVE_IDS.items() if part_id in ids} | (
        {"Case"} if len(finishes) == 2 else set())


@pytest.mark.parametrize("group", GROUPS)
@pytest.mark.parametrize("failure", [
    TimeoutError("cold build"), None, {}, {"error": "building"}, {"error": "building", "items": []}, {"items": None}, {"items": ["x"]},
    [{"unexpected": 1}], "<html>"], ids=repr)
def test_failing_group_keeps_its_last_good_rows(live, group, failure):
    assert present(live) == set(GROUPS)
    live.broken[group] = failure
    live.now[0] = 301
    # Other groups keep updating meanwhile.
    other = "GPU" if group != "GPU" else "PSU"
    live.rows[other] = []
    assert present(live) == set(GROUPS) - {other}

    # Retried soon, not after the full TTL, and the partial result is not taken for a good one.
    calls = live.calls
    live.now[0] = 301 + SffwikiAdapter.FAILURE_TTL_SEC + 1
    live.broken = {name: TimeoutError() for name in GROUPS}
    assert present(live) == set(GROUPS) - {other}
    assert live.calls == calls + 7
    live.broken = {}
    live.now[0] += SffwikiAdapter.FAILURE_TTL_SEC + 1
    live.rows[group] = []
    assert present(live) == set(GROUPS) - {other, group}  # an empty list is a deletion


@pytest.mark.parametrize("group", GROUPS)
def test_first_failure_only_affects_its_group(live, group):
    live.broken[group] = TimeoutError()
    assert present(live) == set(GROUPS) - {group}
    live.broken = {}
    assert present(live) == set(GROUPS) - {group}  # cached
    live.now[0] = SffwikiAdapter.FAILURE_TTL_SEC + 1
    assert present(live) == set(GROUPS)


def test_stale_rows_expire(live):
    assert present(live) == set(GROUPS)
    live.broken["GPU"] = TimeoutError()
    live.now[0] = 999
    assert "GPU" in present(live)
    live.now[0] = 1031
    assert present(live) == set(GROUPS) - {"GPU"}


# --- community overlay ------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    settings = StudioSettings(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "s.db"), STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"), STUDIO_ADMIN_TOKEN="test-token",
        STUDIO_UPLOAD_RATE_LIMIT_PER_MIN=1000, SFFWIKI_FILTER_API_URL="https://filter.example")
    source = Filter()
    c, _ = auth_client(settings, filter_get=source.get, alice=ALICE)
    c.source, c.settings = source, settings
    with c:
        yield c


ALICE_BROWSER = {**BROWSER, "Cookie": "sffwiki_session=alice"}


def test_overlay_is_cached_apart_from_the_live_catalog(client, monkeypatch):
    adapter = client.adapter
    first = send(client, ALICE_BROWSER, 1)
    assert detail(client)["glbUrl"] == first["publishedGlbUrl"]
    fetched, cached = client.source.calls, adapter.get_catalog()
    assert adapter.get_catalog() is cached

    second = send(client, ALICE_BROWSER, 2)
    assert detail(client)["glbUrl"] == second["publishedGlbUrl"]
    assert rollback(client, ADMIN, 1).status_code == 200
    assert detail(client)["glbUrl"] == first["publishedGlbUrl"]
    assert client.source.calls == fetched  # neither refetched the wiki database

    # A change made through another store instance is noticed without an explicit invalidation.
    store = SubmissionStore(client.settings)
    assert store.rollback_revision(COOLER_ID, 2, actor_name="admin")
    assert detail(client)["glbUrl"] == second["publishedGlbUrl"]


def test_overlay_does_not_load_thumbnails(client, monkeypatch):
    sub = send(client, ALICE_BROWSER, 1)
    store = client.adapter.submission_store
    assert store.get_submission(sub["id"]).previewThumbnail
    record, = store.list_approved_for_catalog()
    assert record.previewThumbnail is None
    assert record.model_dump(exclude={"previewThumbnail"}) == store.get_submission(sub["id"]).model_dump(
        exclude={"previewThumbnail"})

    def forbidden(self):
        raise AssertionError("the catalog loaded full submissions")

    monkeypatch.setattr(submissions.SubmissionStore, "list_approved_submissions", forbidden)
    client.adapter.invalidate_cache(live=True)
    for path in ("/catalog", "/available-models", f"/models/{COOLER_ID}", f"/wiki/verify?title={COOLER}"):
        assert client.get(API + path).status_code == 200
