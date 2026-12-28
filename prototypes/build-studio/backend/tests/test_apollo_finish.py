import json
from pathlib import Path

from app.adapters.case_appearance import CaseAppearanceExtractor
from app.adapters.sffwiki_merge import merge_live_cases


def test_apollo_keeps_satin_materials_for_wiki_colors(tmp_path):
    seed = json.loads((Path(__file__).parents[1] / "data/sffwiki_seed.json").read_text())
    live = [{"title": "MCPRUE Apollo S v5", "colorText": "Deep Space Black, Silver"}]
    cases, _ = merge_live_cases(seed, live, CaseAppearanceExtractor(tmp_path / "appearance.db"))
    apollo = next(c for c in cases if c["id"] == "mcprue-apollo-s-v5")
    assert {f["id"]: (f["metalness"], f["roughness"]) for f in apollo["finishes"]} == {
        "obsidian": (0.84, 0.24),
        "silver": (0.88, 0.225),
    }


def test_se_air_has_same_finishes_and_its_own_clearances():
    from types import SimpleNamespace

    from app.adapters.sffwiki_adapter import SffwikiAdapter, load_seed

    metrics = SimpleNamespace(dimensionsMm=[171.8, 261.9, 357.6], detectedNodes=[
        "socket_mobo_itx", "socket_psu_sfx", "socket_fan_top_1", "socket_fan_rear_1",
    ])
    title = "MCPRUE Apollo SE Air"
    sub = SimpleNamespace(wikiTitle=title, validation=SimpleNamespace(metrics=metrics))
    common = dict(id="mcprue-apollo-se-air", name=title, brand="MCPRUE", subtitle="Community")
    case = SffwikiAdapter._community_case(sub, {}, common)
    palette = next(c["finishes"] for c in load_seed()["cases"] if c["id"] == "mcprue-apollo-s-v5")
    assert [finish.model_dump(exclude_none=True) for finish in case.finishes] == palette
    assert case.dimensionsMm == [171.8, 357.6, 252.7]
    assert (case.maxGpuLengthMm, case.maxGpuThicknessMm, case.maxCoolerHeightMm) == (330, 65, 148)
    assert case.fanSupport["rear"] == [92]
    assert case.radSupportMm == [240, 280]
