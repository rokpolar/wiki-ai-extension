"""Native public drafts and HTML evidence retain revision and evidence boundaries."""

import pytest

from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.contract import example_record
from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from app.products.wiki_record import read
from app.sources.specifications import extract_specifications


@pytest.mark.parametrize("category", list(CATEGORIES))
def test_all_categories_roundtrip_current_wiki_facts(category):
    record = example_record(category)
    normalized = normalize_record(record)
    assert normalized["ok"], normalized
    text = (
        "{{"
        + normalized["template"]
        + "\n"
        + "\n".join("|" + k + "=" + v for k, v in normalized["infobox_fields"].items())
        + "\n}}"
    )
    snapshot = PageSnapshot("Product", True, 20, "t", text, "u")
    result = read(
        snapshot, {k: record[k] for k in ("product_id", "category", "manufacturer", "model")}
    )
    assert result["projection_valid"]
    assert result["record"]["fields"] == {
        k: v
        for k, v in normalized["normalized_record"]["fields"].items()
        if isinstance(v, dict) and not v.get("state")
    }
    assert result["record"]["sources"] == record["sources"]


def test_manual_infobox_edit_invalidates_old_projection():
    record = example_record("case")
    normalized = normalize_record(record)
    fields = normalized["infobox_fields"]
    fields["부피"] = "12.34 L"
    text = "{{Case|" + "|".join(k + "=" + v for k, v in fields.items()) + "}}"
    result = read(PageSnapshot("Case", True, 21, "t", text, "u"), {"category": "case"})
    assert not result["projection_valid"]
    assert result["record"]["fields"]["volume"]["value"] == 12.34


def test_span_model_columns_definitions_and_json_ld_remain_distinct():
    html = """<h2>Specifications</h2><table><tr><th rowspan="2">Feature</th><th colspan="2">Models</th></tr>
    <tr><th>A</th><th>B</th></tr><tr><th>Height</th><td>53 mm</td><td>67 mm</td></tr></table>
    <dl><dt>Weight</dt><dd>400 g</dd></dl><script type="application/ld+json">{"@type":"Product","name":"A","additionalProperty":[{"name":"Socket","value":"AM5"}]}</script>"""
    result = extract_specifications(html, "https://maker.example/spec")
    heights = [v for v in result["spec_candidates"] if v["raw_label"] == "Height"]
    assert [v["raw_value"] for v in heights] == ["53 mm", "67 mm"]
    assert all(v["requires_review"] for v in heights)
    assert {t["kind"] for t in result["spec_tables"]} == {
        "html_table",
        "definition_list",
        "json_ld",
    }


def test_fast_html_fetch_uses_common_definition_and_microdata_extractor():
    from app.sources.readable import extract_readable

    result = extract_readable(
        '<dl><dt>Height</dt><dd>53.75 mm</dd></dl><div itemscope itemtype="https://schema.org/Product"><div itemprop="additionalProperty" itemscope itemtype="https://schema.org/PropertyValue"><span itemprop="name">Weight</span><span itemprop="value">400 g</span></div></div>',
        "https://maker.example/p",
    )
    assert any(
        c["raw_value"] == "53.75 mm" and c["raw_units"] == ["mm"] for c in result["spec_candidates"]
    )
    assert any(c["raw_value"] == "400 g" for c in result["spec_candidates"])


def test_json_ld_units_and_literal_source_property_are_preserved():
    import json

    prop = {"name": "Height", "value": 53.75, "unitText": "mm", "description": "with fan"}
    html = (
        '<script type="application/ld+json">'
        + json.dumps({"@type": "Product", "name": "Model A", "additionalProperty": [prop]})
        + "</script>"
    )
    item = extract_specifications(html, "https://maker.example/p")["spec_candidates"][0]
    assert item["raw_value"] == "53.75 mm" and item["raw_property"] == prop
    assert item["table_title"] == "Model A"


def test_separate_configuration_tables_never_combine_unique_dimensions():
    from app.sources.product import extract_generic

    html = "<h1>Case</h1><h2>Configuration A</h2><table><tr><th>Height</th><td>53 mm</td></tr><tr><th>Width</th><td>100 mm</td></tr></table><h2>Configuration B</h2><table><tr><th>Height</th><td>67 mm</td></tr><tr><th>Length</th><td>200 mm</td></tr></table>"
    result = extract_specifications(html, "https://maker.example/p")
    assert all(c["requires_review"] and c["scope_conflict"] for c in result["spec_candidates"])
    generic = extract_generic(html, "https://maker.example/p")
    assert not generic["specs"].get("length")
    assert "Height / Configuration A" in generic["extra_specs"]
    assert "Height / Configuration B" in generic["extra_specs"]
