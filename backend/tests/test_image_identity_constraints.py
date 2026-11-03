import json

import pytest

from app.plugin.image_evaluation import advisory_evidence, evaluate_candidate
from app.plugin.photo_acquisition import judge_product_match
from app.plugin.photo_extract import extract_image_candidates


@pytest.mark.parametrize(
    "field,wanted,seen,reason",
    [
        ("sku", "CP-9020186", "CP-9020284", "sku_mismatch"),
        ("hardware_revision", "v1", "v2", "hardware_revision_mismatch"),
        ("manufacturer", "Seasonic", "Corsair", "manufacturer_mismatch"),
        ("color", "black", "white", "color_mismatch"),
        ("series", "SPX", "SGX", "series_mismatch"),
    ],
)
def test_contradicting_identity_cannot_verify(field, wanted, seen, reason):
    result = judge_product_match(
        {"model_number": "SF750", field: wanted},
        {"caption": "SF750", "models": ["SF750"], "structured": {field: seen}},
    )
    assert result["match_status"] == "rejected"
    assert result["reason_code"] == reason
    assert result["comparisons"]


@pytest.mark.parametrize(
    "wanted,seen,status",
    [
        ("SF750 Platinum ATX 2.4", "SF750 Platinum ATX 3.1", "rejected"),
        ("FOCUS SPX (2021)", "FOCUS SPX (2024)", "rejected"),
        ("SF750 ATX 3.1", "SF750", "needs_review"),
    ],
)
def test_generation_is_required_even_when_number_is_exact(wanted, seen, status):
    assert (
        judge_product_match(
            {"model": wanted, "model_number": "SF750"},
            {"caption": seen, "models": ["SF750"], "direct_product_image": True},
        )["match_status"]
        == status
    )


def test_shared_series_image_requires_review_instead_of_blanket_rejection():
    products = [
        {"@type": "Product", "sku": sku, "image": "/shared.png"} for sku in ["SP750", "SP850"]
    ]
    row = extract_image_candidates(
        '<script type="application/ld+json">' + json.dumps(products) + "</script>",
        "https://maker.example/",
        {"model_number": "SP750"},
    )[0]
    assert judge_product_match({"model_number": "SP750"}, row)["reason_code"] == "multiple_models"


def test_ai_and_scores_never_grant_approval():
    class Provider:
        def analyze(self, **kwargs):
            return {
                "match_status": "verified",
                "rights_status": "verified",
                "observations": ["label SF750"],
            }

    evidence = advisory_evidence(Provider(), image_sha256="a" * 64, identity={}, evidence={})
    assert "match_status" not in evidence
    assert (
        judge_product_match({"model_number": "SF750"}, {**evidence, "models": ["SF750"]})[
            "match_status"
        ]
        == "needs_review"
    )
    assert (
        evaluate_candidate(
            {"file_status": "ready", "file_validation": {"width": 4096, "height": 4096}}
        )
        > 0
    )


@pytest.mark.parametrize(
    "identity,caption",
    [
        ({"model_number": "SF750"}, "CORSAIR SF750L"),
        ({"model": "FOCUS SPX (2021)"}, "FOCUS SGX (2021)"),
    ],
)
def test_similar_numbers_and_series_are_distinct(identity, caption):
    assert judge_product_match(identity, {"caption": caption})["match_status"] == "rejected"


@pytest.mark.parametrize(
    "identity,observed,reason",
    [
        (
            {"model_number": "SF750", "sku": "CP-9020186"},
            {"caption": "SF750", "models": ["SF750"]},
            "sku_unconfirmed",
        ),
        (
            {"model_number": "SF750", "output": "750"},
            {"caption": "SF750 850W (2021)", "models": ["SF750"]},
            "output_mismatch",
        ),
        (
            {"model_number": "SF750", "hardware_revision": "v1"},
            {"caption": "SF750 v100", "models": ["SF750"]},
            "revision_unconfirmed",
        ),
    ],
)
def test_explicit_product_discriminators_cannot_be_omitted_or_prefix_matched(
    identity, observed, reason
):
    assert judge_product_match(identity, observed)["reason_code"] == reason
