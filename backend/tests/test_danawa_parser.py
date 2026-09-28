"""다나와 검색 결과 파서 테스트."""

from pathlib import Path

import pytest

from app.bot.danawa import DanawaParseError, parse_danawa_search_text

B850I_FIXTURE = Path(__file__).parent / "fixtures" / "danawa_b850i.txt"
MOTHERBOARD_FIXTURE = Path(__file__).parent / "fixtures" / "danawa_motherboard_list.txt"
B850I_FILTER = {
    "include_keywords": ["B850I", "M-iTX", "AMD B850"],
    "exclude_keywords": ["중고", "데스크탑", "완제품"],
}
MOTHERBOARD_FILTER = {
    "exclude_keywords": ["중고", "데스크탑", "완제품"],
}


def test_parse_danawa_b850i_fixture():
    text = B850I_FIXTURE.read_text(encoding="utf-8")
    items = parse_danawa_search_text(text, product_filter=B850I_FILTER)
    titles = [item["page_title"] for item in items]
    assert any("MSI MPG B850I" in t for t in titles)
    assert any("ASRock B850I Lightning" in t for t in titles)
    assert all("중고" not in t for t in titles)
    assert len(items) >= 3


def test_parse_danawa_motherboard_list_fixture():
    text = MOTHERBOARD_FIXTURE.read_text(encoding="utf-8")
    items = parse_danawa_search_text(text, product_filter=MOTHERBOARD_FILTER)
    titles = [item["page_title"] for item in items]
    assert any("GIGABYTE B850M" in t for t in titles)
    assert any("MSI MAG B860M" in t for t in titles)
    assert any("ASUS PRIME B650M" in t for t in titles)
    assert len(items) >= 3


def test_parse_danawa_empty_raises():
    with pytest.raises(DanawaParseError) as exc:
        parse_danawa_search_text("검색 결과 없음", product_filter=B850I_FILTER)
    assert exc.value.code == "DANAWA_EMPTY"
