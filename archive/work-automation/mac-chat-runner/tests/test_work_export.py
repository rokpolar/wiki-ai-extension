"""Moving to hosted Work never replays sent rows or edits the original files."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("export_work", ROOT / "export_work.py")
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)

PRODUCT = {"category": "case", "manufacturer": "SilverStone", "model": "SG13"}


def test_only_pending_rows_are_exported_without_touching_input():
    state = {
        "jobs": [
            {"state": s, "seed": PRODUCT}
            for s in ("pending", "reported", "needs_review")
        ]
    }
    before = json.dumps(state)
    result = exporter.export_products(state=state)
    assert result["count"] == 1 and result["products"][0]["model"] == "SG13"
    assert json.dumps(state) == before


@pytest.mark.parametrize("active", ["claimed", "submitted"])
def test_export_refuses_uncertain_inflight_work(active):
    with pytest.raises(ValueError, match="전송 중"):
        exporter.export_products(state={"jobs": [{"state": active, "seed": PRODUCT}]})


def test_workbook_mismatch_does_not_export():
    with pytest.raises(ValueError, match="해시"):
        exporter.export_products(
            {"sha256": "one"}, {"seed_source": {"sha256": "two"}, "jobs": []}
        )


def test_category_filter_precedes_offset_and_limit_and_preserves_pending_order():
    products = [
        dict(PRODUCT, category=category, model=model)
        for category, model in (
            ("case", "SG13"),
            ("cpu", "Ryzen 7 7800X3D"),
            ("gpu", "RTX 4060"),
            ("cpu", "Ryzen 7 9700X"),
            ("cpu", "Ryzen 7 9800X3D"),
        )
    ]
    state = {"jobs": [{"state": "pending", "seed": p} for p in products]}
    state["jobs"].append({"state": "reported", "seed": products[-1]})
    before = json.dumps(state)
    result = exporter.export_products(
        state=state, categories=["cpu"], offset=1, limit=1
    )
    assert result["count"] == 1
    assert result["products"][0]["model"] == "Ryzen 7 9700X"
    assert json.dumps(state) == before


@pytest.mark.parametrize(
    "selection",
    [{"categories": ["unsupported"]}, {"limit": 0}, {"limit": -1}, {"offset": -1}],
)
def test_invalid_selection_never_exports_a_larger_unfiltered_list(selection):
    with pytest.raises(ValueError):
        exporter.export_products(seed={"products": [PRODUCT]}, **selection)


def test_selection_past_end_is_an_empty_allowlist():
    result = exporter.export_products(seed={"products": [PRODUCT]}, offset=1, limit=3)
    assert result == {"products": [], "count": 0}


def test_cli_writes_allowlist_without_overwriting_ledger_or_existing_output(tmp_path):
    state = tmp_path / "state.json"
    output = tmp_path / "work.json"
    state.write_text(json.dumps({"jobs": [{"state": "pending", "seed": PRODUCT}]}))
    before = state.read_bytes()
    command = [
        sys.executable,
        str(ROOT / "export_work.py"),
        "--state",
        str(state),
        "--output",
        str(output),
    ]
    subprocess.run(command, check=True, capture_output=True)
    assert json.loads(output.read_text())["count"] == 1
    assert subprocess.run(command, capture_output=True).returncode != 0
    command[-1] = str(state)
    assert subprocess.run(command, capture_output=True).returncode != 0
    assert state.read_bytes() == before
