"""Duplicate image jobs, stage resume, separated verdicts and the orphan repair."""

import json

import pytest

import app.images.acquisition as photo_acquisition
import app.images.jobs as photo_jobs
import app.images.views as photo_views
import app.storage.db as db
from app.cli import image_job_repair
from app.documents import pipeline
from app.integrations.mediawiki.errors import WikiUnavailableError
from app.integrations.mediawiki.revisions import PageSnapshot
from tests.documents.test_web_documents import wiki  # noqa: F401
from tests.drafts.test_draft_publication import PRINCIPAL
from tests.support.photo_dependencies import patch_photo_dependency

PSU = dict(category="psu", manufacturer="Be Quiet", model="SFX Power 3 450W")
VARIANT = "Be Quiet SFX Power 3 450W"
EXISTING = "Be quiet! SFX Power 3 450W"


def jobs():
    with db.connect() as conn:
        photo_jobs.ensure(conn)
        return conn.execute("SELECT * FROM image_jobs ORDER BY job_id").fetchall()


def found(status="no_match", exact=None, probable=(), complete=True):
    return {
        "exact_match": {"page_title": exact} if exact else None,
        "probable_matches": [{"page_title": title} for title in probable],
        "search_complete": complete,
        "match_status": status,
    }


@pytest.fixture
def search(monkeypatch):
    calls = []

    def install(result):
        def fake(**kwargs):
            calls.append(kwargs)
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(pipeline, "find_product_pages", fake)
        return calls

    return install


@pytest.fixture(autouse=True)
def no_file(monkeypatch):
    patch_photo_dependency(
        monkeypatch, "default_file_lookup", lambda filename: {"observed_file_status": "missing"}
    )


def prepare(title=VARIANT, product=PSU, run="run"):
    return pipeline.prepare(PRINCIPAL, {}, title, run, "publish", product=product)


def test_variant_title_of_an_existing_page_opens_no_job(wiki, search):  # noqa: F811
    search(found("candidate_found", exact=EXISTING))
    result = prepare()
    assert result["prepared"] is False
    assert result["error_code"] == "existing_page_title_differs"
    assert result["existing_page_title"] == EXISTING
    assert jobs() == []


def test_ambiguous_match_also_stops(wiki, search):  # noqa: F811
    search(found("ambiguous", probable=[EXISTING, "Other"]))
    assert prepare()["error_code"] == "existing_page_title_differs"


def test_search_failure_warns_and_never_blocks(wiki, search):  # noqa: F811
    search(WikiUnavailableError("down"))
    result = prepare()
    assert result["prepared"] is True
    assert result["warnings"] == ["duplicate_check_incomplete"]


def test_incomplete_search_warns(wiki, search):  # noqa: F811
    search(found("incomplete", complete=False))
    assert prepare()["warnings"] == ["duplicate_check_incomplete"]


def test_same_title_match_is_not_a_conflict(wiki, search):  # noqa: F811
    search(found("candidate_found", exact=VARIANT))
    assert prepare()["prepared"] is True


def test_existing_page_is_not_searched(wiki, search):  # noqa: F811
    calls = search(found())
    wiki.pages[VARIANT] = PageSnapshot(VARIANT, True, 5, "t", "{{PSU}}", "u", 42, 0)
    prepare()
    assert calls == []


def test_general_article_is_not_searched(wiki, search):  # noqa: F811
    calls = search(found())
    pipeline.prepare(PRINCIPAL, {}, "안내 문서", "run", "publish", product=None)
    assert calls == []


def test_exact_retry_does_not_search_again(wiki, search):  # noqa: F811
    calls = search(found())
    first = prepare()
    search(found("candidate_found", exact=EXISTING))
    second = prepare()
    assert second["preparation_id"] == first["preparation_id"]
    assert len(calls) == 1


def test_hardware_revision_reaches_the_search(wiki, search):  # noqa: F811
    calls = search(found())
    prepare(product={**PSU, "hardware_revision": "V2"})
    assert calls[0]["product_name"] == "SFX Power 3 450W V2"


def test_same_product_with_different_real_pages_keeps_separate_jobs(wiki, search):  # noqa: F811
    search(found())
    first = prepare("Page One", run="a")
    second = prepare("Page Two", run="b")
    assert first["image_job_id"] != second["image_job_id"]


def query(url, **fields):
    return {"url": url, "at": 1, **fields}


def stage(*queries, limited=False):
    return {"performed": True, "limited": limited, "queries": list(queries)}


def test_temporary_failure_keeps_the_stage_open():
    current = stage(query("u", result="source_unavailable"))
    assert photo_views._stage_done(current) is False
    assert photo_views._stage_failures(current) == [{"url": "u", "reason": "source_unavailable"}]
    assert photo_views._stage_done(stage(query("u", status=503))) is False


@pytest.mark.parametrize("status", [404, 410, 200])
def test_final_answers_finish_the_stage(status):
    assert photo_views._stage_done(stage(query("u", status=status))) is True


def test_later_success_clears_an_old_failure():
    current = stage(query("u", result="source_unavailable"), query("u", status=200))
    assert photo_views._stage_done(current) is True


def test_redirected_source_matches_its_requested_url():
    current = stage(
        query("u", result="source_unavailable"), query("final", source_url="u", status=200)
    )
    assert photo_views._stage_failures(current) == []


def test_budget_stop_is_recorded_and_a_full_pass_clears_it():
    current = stage(query("u", result="budget_limited"), limited=True)
    photo_acquisition._refresh_limited(current)
    assert current["limited"] is True
    current["queries"].append(query("u", status=200, candidate_count=2, validated_count=2))
    photo_acquisition._refresh_limited(current)
    assert current["limited"] is False


def test_unvalidated_candidates_keep_the_limit():
    current = stage(query("u", status=200, candidate_count=3, validated_count=1))
    photo_acquisition._refresh_limited(current)
    assert current["limited"] is True


def test_old_rows_without_new_fields_still_read():
    assert photo_views._stage_done({"performed": True, "limited": False, "queries": []}) is True
    assert photo_views._stage_done({}) is False


def test_view_reports_pending_stage_and_reason():
    stages = photo_views.empty_stages()
    stages["wiki_file"]["performed"] = True
    stages["official_page"].update(stage(query("u", status=502)))
    view = photo_views._search_view(stages, False)
    assert "official_page" in view["pending_stages"]
    assert view["stage_failures"] == {"official_page": [{"url": "u", "reason": "http_502"}]}


def test_dead_official_page_can_still_finish_the_search():
    stages = photo_views.empty_stages()
    stages["wiki_file"]["performed"] = True
    stages["official_page"].update(stage(query("u", status=404)))
    stages["official_media"].update(stage(query("m", status=404)))
    stages["commons_external"].update(stage(query("c", status=200)))
    assert photo_acquisition._search_complete(stages, external_required=True) is True


def test_assessment_keeps_each_question_apart():
    job = {
        "file_status": "verified",
        "match_status": "verified",
        "rights_status": "needs_review",
        "selected": {
            "rights_holder": "Maker",
            "license_name": "",
            "attribution_text": "Photo by Maker",
            "file_validation": {"status": "passed"},
        },
    }
    result = photo_views.assessment(job)
    assert result["file_exists"] is True
    assert result["model_match"] == "verified"
    assert result["license"]["status"] == "needs_review"
    assert result["upload_permission"] == "not_granted"
    assert result["quality"] == "passed"
    assert result["attribution"] == "Photo by Maker"
    assert photo_views.assessment(job, approved=True)["upload_permission"] == "approved"


def test_stored_default_reason_is_not_shown_after_a_search(wiki, search):  # noqa: F811
    search(found())
    prepared = prepare()
    job = photo_views.public_job(prepared["image_job_id"])
    assert job["search"]["progress"] == "partial"
    assert job["last_failure_reason"] == ""
    assert job["assessment"]["upload_permission"] == "not_granted"


def job_row(key, *, page_id=None, candidates=(), filename=""):
    with db.connect() as conn:
        photo_jobs.ensure(conn)
        job_id = photo_jobs._insert_job(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key=key,
            product_id="psu:bequiet:sfxpower3450w",
            title=key,
            page_id=page_id,
            review=0,
            created_at=1,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=?, wiki_filename=? WHERE job_id=?",
            (json.dumps({"candidates": list(candidates)}), filename, job_id),
        )
    return job_id


def merged(job_id):
    with db.connect() as conn:
        return conn.execute(
            "SELECT merged_into FROM image_jobs WHERE job_id=?", (job_id,)
        ).fetchone()[0]


def test_repair_previews_by_default():
    keeper = job_row("page:472", page_id=472, candidates=[{"id": 1}])
    orphan = job_row("title:be quiet sfx")
    result = image_job_repair.repair()
    assert result["applied"] is False
    assert result["actions"][0]["merge_into"] == keeper
    assert merged(orphan) is None


def test_repair_merges_without_deleting_and_is_repeatable():
    keeper = job_row("page:472", page_id=472, candidates=[{"id": 1}])
    orphan = job_row("title:be quiet sfx")
    image_job_repair.repair(apply=True)
    assert merged(orphan) == keeper
    assert len(jobs()) == 2
    assert image_job_repair.repair(apply=True)["actions"] == []


def test_repair_holds_when_both_sides_have_candidates():
    job_row("page:472", page_id=472, candidates=[{"id": 1}])
    orphan = job_row("title:be quiet sfx", candidates=[{"id": 2}])
    result = image_job_repair.repair(apply=True)
    assert result["actions"][0]["hold"] == "both_have_candidates"
    assert merged(orphan) is None


def test_repair_keeps_an_orphan_with_a_result():
    job_row("page:472", page_id=472)
    orphan = job_row("title:be quiet sfx", filename="A.jpg")
    assert image_job_repair.repair(apply=True)["actions"][0]["hold"] == "orphan_has_result"
    assert merged(orphan) is None


def test_repair_needs_one_page_job():
    orphan = job_row("title:be quiet sfx")
    assert image_job_repair.repair(apply=True)["actions"][0]["hold"] == "page_job_not_unique"
    assert merged(orphan) is None
