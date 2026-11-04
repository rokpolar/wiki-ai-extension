import hashlib
import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from seed import HEADERS, load_seed  # noqa: E402
from work_bundle import prepare, write_bundle  # noqa: E402


def workbook(path, changes=None):
    values = [HEADERS]
    for i in range(3):
        row = {
            "category": "Case",
            "manufacturer": "SilverStone",
            "product_name": f"SG{13+i}",
            "model": f"SG{13+i}",
            "official_source_url": "https://maker.example/model",
            "queue_action": "new_draft_candidate",
        }
        row.update((changes or {}).get(i, {}))
        values.append([row.get(k, "") for k in HEADERS])
    rows = []
    for r, values_row in enumerate(values, 1):
        cells = "".join(
            f'<c r="{chr(65+c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
            for c, v in enumerate(values_row)
        )
        rows.append(f'<row r="{r}">{cells}</row>')
    with ZipFile(path, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Seed products" sheetId="1" r:id="r1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            + "".join(rows)
            + "</sheetData></worksheet>",
        )
    return load_seed(path)


def test_pending_only_export_preserves_ledger_and_excludes_private_fields(tmp_path):
    seed = workbook(tmp_path / "seed.xlsx")
    state = {
        "seed_source": {k: seed[k] for k in ("path", "sha256", "sheet")},
        "jobs": [
            {
                "seed": p,
                "state": s,
                "nonce": "secret",
                "client": "private",
                "reason": "approval_required",
            }
            for p, s in zip(
                seed["products"], ["reported", "needs_review", "pending"], strict=True
            )
        ],
    }
    original = deepcopy(state)
    manifest, excluded = prepare(seed, state)
    assert [p["source_row"] for p in manifest["products"]] == [4]
    assert excluded == {"reported": 1, "needs_review": 1}
    assert state == original
    text = json.dumps(manifest)
    assert all(s not in text for s in ("secret", "private", str(tmp_path)))
    output = tmp_path / "bundle"
    batch = write_bundle(output, manifest, excluded, account_id="b" * 64)
    prompt = (output / "WORK_PROMPT.md").read_text()
    assert batch in prompt and "{{BATCH_ID}}" not in prompt
    assert "b" * 64 in prompt and "{{ACCOUNT_ID}}" not in prompt
    assert "work_complete_seed_item" in prompt and "max_items=3" in prompt
    assert (output / "seed-manifest.json").stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        write_bundle(output, manifest, excluded, account_id="b" * 64)


@pytest.mark.parametrize(
    "cause", ["claimed", "submitted", "different_hash", "altered_row", "missing_row"]
)
def test_unsettled_or_changed_web_state_cannot_be_exported(tmp_path, cause):
    seed = workbook(tmp_path / "seed.xlsx")
    state = {
        "seed_source": {k: seed[k] for k in ("sha256", "sheet")},
        "jobs": [{"seed": deepcopy(p), "state": "pending"} for p in seed["products"]],
    }
    if cause in {"claimed", "submitted"}:
        state["jobs"][0]["state"] = cause
    elif cause == "different_hash":
        state["seed_source"]["sha256"] = "bad"
    elif cause == "altered_row":
        state["jobs"][0]["seed"]["model"] = "Other product"
    else:
        state["jobs"].pop()
    with pytest.raises(ValueError):
        prepare(seed, state)


def test_cli_requires_explicit_selection_and_keeps_excel_bytes(tmp_path):
    source = tmp_path / "seed.xlsx"
    workbook(source)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    command = [
        sys.executable,
        str(ROOT / "work_bundle.py"),
        "--seed",
        str(source),
        "--output",
        str(tmp_path / "export"),
        "--account-id",
        "b" * 64,
    ]
    assert subprocess.run(command, capture_output=True).returncode == 2
    result = subprocess.run([*command, "--all-seed"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["items"] == 3
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_excel_and_server_use_the_same_duplicate_identity(tmp_path):
    with pytest.raises(ValueError, match="중복 모델"):
        workbook(
            tmp_path / "duplicate.xlsx", {0: {"model": "SG-13"}, 1: {"model": "SG13"}}
        )
    seed = workbook(
        tmp_path / "korean.xlsx",
        {
            0: {"manufacturer": "제조사하나", "model": "한글모델"},
            1: {"manufacturer": "제조사둘", "model": "한글모델"},
        },
    )
    assert len(prepare(seed)[0]["products"]) == 3


@pytest.mark.parametrize(
    "change",
    [
        {"official_source_url": "https://user:secret@maker.example/"},
        {"manufacturer": "-"},
        {"product_name": "x" * 256},
        {"seed_id": "invented"},
    ],
)
def test_export_rejects_server_invalid_manifest_before_writing(tmp_path, change):
    seed = workbook(tmp_path / "seed.xlsx")
    seed["products"][0].update(change)
    with pytest.raises(ValueError):
        prepare(seed)
    value, excluded = prepare(workbook(tmp_path / "valid.xlsx"))
    value["products"][0].update(change)
    output = tmp_path / "export"
    with pytest.raises(ValueError):
        write_bundle(output, value, excluded, account_id="b" * 64)
    assert not output.exists()
