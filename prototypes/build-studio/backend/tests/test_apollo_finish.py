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
