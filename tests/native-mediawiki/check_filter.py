"""Read current manual wiki edits through the Cargo-backed filter adapter."""

import json
import os
import sys
from pathlib import Path

os.environ["CARGO_PRODUCT_INDEX"] = "true"
filter_directory = os.environ.get("FILTER_EXTENSION_SOURCE_DIR")
if not filter_directory:
    raise SystemExit("Set FILTER_EXTENSION_SOURCE_DIR to the filter/ folder of the sffwiki checkout")
filter_source = Path(filter_directory).resolve()
if not (filter_source / "backend/mediawiki_read.py").is_file():
    raise SystemExit(
        "FILTER_EXTENSION_SOURCE_DIR must point to the filter/ folder of the sffwiki checkout"
    )
sys.path.insert(0, str(filter_source / "backend"))
from mediawiki_read import fetch_wikitext_batch, list_pages_using_template  # noqa: E402
from template_parse import parse_template_fields  # noqa: E402
from index_builder import refresh_group  # noqa: E402

titles = list_pages_using_template("Case", 100)
assert titles and all(not title.startswith("초안:") for title in titles)
texts, _ = fetch_wikitext_batch(titles)
boxes = [parse_template_fields(text, {"Case"}) for text in texts.values()]
assert any(box and box.get("부피") == "12.34 L" for box in boxes)
index = refresh_group("Case")
assert any(item["num"].get("부피") == 12.34 for item in index["items"]), index
print(
    json.dumps(
        {
            "cargo_candidates": len(titles),
            "drafts_excluded": True,
            "manual_wiki_volume_observed": "12.34 L",
            "read_source": "current_wikitext",
            "filter_index_volume_verified": True,
        }
    )
)
