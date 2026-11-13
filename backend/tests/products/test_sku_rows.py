"""One SKU JSON reader for documents, record comparison and structured reads."""

import pytest

from app.products.memory import SKU_PARAM, load_sku_rows


@pytest.mark.parametrize(
    ("raw", "rows"),
    [
        ("", []),
        (None, []),
        ("[]", []),
        ('[{"sku":"A"}]', [{"sku": "A"}]),
        ('<nowiki>[{"sku":"A"}]</nowiki>', [{"sku": "A"}]),
        ('<NOWIKI>[{"sku":"A"}]</NOWIKI>', [{"sku": "A"}]),
        ("{}", None),
        ('"A"', None),
        ('[{"sku":"A"}, 3]', None),
        ("[{", None),
    ],
)
def test_sku_rows_accept_only_a_list_of_objects(raw, rows):
    assert load_sku_rows(raw) == rows


def test_structured_read_keeps_a_malformed_sku_value_raw():
    from types import SimpleNamespace

    from app.products.wiki_record import read

    text = '{{DRAM|이름=Acme DDR5|제조사=Acme|SKU 사양="X"}}'
    result = read(SimpleNamespace(wikitext=text, revision_id=1), {"category": "ram"})
    assert result["record"]["skus"] == []
    assert {"field": "skus", "raw_value": '"X"'} in result["unresolved_fields"]
    assert SKU_PARAM == "SKU 사양"
