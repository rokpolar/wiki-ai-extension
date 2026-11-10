"""Related CPU names are evidence to compare, not universal creation blockers."""

import pytest

from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import product_pipeline as pipeline
from app.products import search
from app.products.match import score_candidate
from tests.collection_helpers import gallery_items
from tests.test_policy_drafts import _fn
from tests.test_product_pipeline import configure


@pytest.mark.parametrize(
    "requested,maker,candidate",
    [
        ("Ryzen 7 9700X", "AMD", "AMD Ryzen 7 7800X3D"),
        ("Ryzen 7 9800X3D", "AMD", "AMD Ryzen 7 7800X3D"),
        ("Ryzen 5 7600", "AMD", "AMD Ryzen 5 7600X"),
        ("Core i5-14400", "Intel", "Intel Core i5-14400F"),
        ("Core i7-14700K", "Intel", "Intel Core i7-14700KF"),
        ("Core Ultra 5 245K", "Intel", "Intel Core Ultra 7 265K"),
    ],
)
def test_complete_distinct_cpu_models_remain_noneditable_candidates(requested, maker, candidate):
    result = score_candidate(
        {"page_title": candidate, "wikitext": "{{CPU|이름=" + candidate + "}}"},
        product_name=requested,
        manufacturer=maker,
    )
    assert result and result["distinct_cpu_model"]
    assert not result["exact"] and not result["auto_edit_allowed"]


@pytest.mark.parametrize(
    "requested,title,body_name,maker",
    [
        ("Ryzen 7 9700X", "AMD Ryzen 7", "AMD Ryzen 7", "AMD"),
        ("Ryzen 7 9700X", "AMD Ryzen 7 9700X OEM", "AMD Ryzen 7 9700X OEM", "AMD"),
        ("Ryzen 7 9700X", "AMD Ryzen 7 7800X3D", "AMD Ryzen 7", "AMD"),
        ("Ryzen 7 9700X", "AMD Ryzen 7 7800X3D", "AMD Ryzen 7 9800X3D", "AMD"),
        ("Ryzen 7", "AMD Ryzen 7 7800X3D", "AMD Ryzen 7 7800X3D", "AMD"),
        ("Ryzen 7 9700X", "AMD Ryzen 7 9700X", "AMD Ryzen 7 7800X3D", "AMD"),
        ("Ryzen 7 9700X", "Ryzen 7 9700 X", "Ryzen 7 9700 X", "AMD"),
        ("Ryzen 7 9700X", "AMD Ryzen 7 7800X3D", "AMD Ryzen 7 7800X3D", "Other"),
        ("Ryzen 7 9700X", "AMD Ryzen 5 9700X", "AMD Ryzen 5 9700X", "AMD"),
        ("Core i5-14400", "Intel Core i7-14400", "Intel Core i7-14400", "Intel"),
    ],
)
def test_incomplete_conflicting_or_equal_names_do_not_prove_distinct_identity(
    requested, title, body_name, maker
):
    result = score_candidate(
        {"page_title": title, "wikitext": "{{CPU|이름=" + body_name + "}}"},
        product_name=requested,
        manufacturer=maker,
    )
    assert result and not result["distinct_cpu_model"]


@pytest.mark.parametrize(
    "body",
    [
        "",
        "{{CPU|소켓=AM5}}",
        "{{UnknownCPUAlias|이름=AMD Ryzen 7 9700X}}",
        "{{Case|이름=AMD Ryzen 7 7800X3D}}",
        "본문에는 Ryzen 7 9700X가 적혀 있다.",
    ],
)
def test_missing_or_non_cpu_identity_evidence_cannot_unblock_new_creation(monkeypatch, body):
    wiki = configure(monkeypatch)
    _cpu_search(monkeypatch, wiki, {"AMD Ryzen 7 7800X3D": body})
    result = _fn("prepare_product")("cpu", "AMD", "Ryzen 7 9700X", "no-identity-proof")
    assert not result["prepared"] and result["error_code"] == "product_match_unresolved"
    assert not gallery_items() and not wiki.saved


def _cpu_search(monkeypatch, wiki, candidates, *, complete=True):
    monkeypatch.setattr(pipeline, "find_product_pages", search.find_product_pages)
    monkeypatch.setattr(
        search,
        "product_title_index",
        lambda: (list(candidates), complete, None if complete else "timeout"),
    )
    monkeypatch.setattr(search, "search_product_titles", lambda q: (list(candidates), True))
    monkeypatch.setattr(
        search, "get_pages_wikitext", lambda titles: {t: candidates.get(t) for t in titles}
    )
    wiki.page = PageSnapshot("AMD Ryzen 7 9700X", False, None, "t", "", "u")


@pytest.mark.parametrize(
    "maker,model,candidate",
    [
        ("AMD", "Ryzen Threadripper PRO 7995WX", "AMD Ryzen Threadripper PRO 7985WX"),
        ("Intel", "Xeon Gold 6448Y", "Intel Xeon Gold 6430"),
        ("Intel", "Pentium Gold G7400", "Intel Pentium Gold G6400"),
    ],
)
def test_unrecognized_cpu_families_report_unresolved_identity(monkeypatch, maker, model, candidate):
    wiki = configure(monkeypatch)
    _cpu_search(monkeypatch, wiki, {candidate: "{{CPU|이름=" + candidate + "}}"})
    result = _fn("prepare_product")("cpu", maker, model, "unrecognized-family")
    assert not result["prepared"] and result["error_code"] == "product_match_unresolved"
    match = result["matches"]["probable_matches"][0]
    assert match["distinct_cpu_model"] is False and not match["auto_edit_allowed"]
    assert not gallery_items() and not wiki.saved


@pytest.mark.parametrize("model", ["Ryzen 7 9700X", "Ryzen 7 9800X3D"])
def test_prepare_new_cpu_preserves_distinct_candidates_and_never_edits_them(monkeypatch, model):
    wiki = configure(monkeypatch)
    _cpu_search(monkeypatch, wiki, {"AMD Ryzen 7 7800X3D": "{{CPU|이름=AMD Ryzen 7 7800X3D}}"})
    wiki.page = PageSnapshot(f"AMD {model}", False, None, "t", "", "u")
    result = _fn("prepare_product")("cpu", "AMD", model, "new-cpu", publication_intent="publish")
    assert result["prepared"] and result["page_title"] == f"AMD {model}"
    assert result["page_mode"] == "new" and result["base_revision_id"] is None
    assert result["matches"]["probable_matches"][0]["page_title"] == "AMD Ryzen 7 7800X3D"
    assert result["matches"]["probable_matches"][0]["distinct_cpu_model"]
    assert wiki.saved == []


@pytest.mark.parametrize(
    "complete,category,ambiguous",
    [(False, "cpu", False), (True, "case", False), (True, "cpu", True)],
)
def test_distinct_candidate_does_not_override_incomplete_or_unresolved_search(
    monkeypatch, complete, category, ambiguous
):
    wiki = configure(monkeypatch)
    candidates = {"AMD Ryzen 7 7800X3D": "{{CPU|이름=AMD Ryzen 7 7800X3D}}"}
    if ambiguous:
        candidates["AMD Ryzen 7"] = "{{CPU|이름=AMD Ryzen 7}}"
    _cpu_search(monkeypatch, wiki, candidates, complete=complete)
    result = _fn("prepare_product")(
        category, "AMD", "Ryzen 7 9700X", "blocked-cpu", publication_intent="publish"
    )
    assert not result["prepared"] and result["error_code"] == "product_match_unresolved"
    assert gallery_items() == [] and wiki.saved == []


def test_existing_exact_cpu_target_takes_precedence_over_related_models(monkeypatch):
    wiki = configure(monkeypatch)
    _cpu_search(
        monkeypatch,
        wiki,
        {
            "AMD Ryzen 7 7800X3D": "{{CPU|이름=AMD Ryzen 7 7800X3D}}",
            "AMD Ryzen 7 9700X": "{{CPU|이름=AMD Ryzen 7 9700X}}",
        },
    )
    wiki.page = PageSnapshot(
        "AMD Ryzen 7 9700X", True, 123, "t", "{{CPU|이름=AMD Ryzen 7 9700X}}", "u"
    )
    result = _fn("prepare_product")("cpu", "AMD", "Ryzen 7 9700X", "exact-cpu")
    assert result["prepared"] and result["page_mode"] == "edit"
    assert result["page_title"] == "AMD Ryzen 7 9700X" and result["base_revision_id"] == 123
    assert wiki.saved == []
