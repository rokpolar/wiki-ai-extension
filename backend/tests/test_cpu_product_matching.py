"""Related CPU names are evidence to compare, not universal creation blockers."""

import pytest

from app.products.match import score_candidate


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
