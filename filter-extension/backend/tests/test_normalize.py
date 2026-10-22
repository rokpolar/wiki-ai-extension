from normalize import (
    clean_text,
    distinct_values,
    is_numeric_value,
    numeric_ratio,
    parse_dimensions,
    parse_number,
)


def test_parse_number_basic():
    assert parse_number("300mm") == (300.0, "mm")
    assert parse_number("11.2 L") == (11.2, "L")
    assert parse_number("165 W") == (165.0, "W")


def test_parse_number_thousands_and_currency():
    assert parse_number("599,000원") == (599000.0, "원")
    assert parse_number("1,234.5 g") == (1234.5, "g")


def test_parse_number_none():
    assert parse_number("") == (None, None)
    assert parse_number("ATX") == (None, None)


def test_parse_dimensions():
    assert parse_dimensions("300 x 130 x 60") == [300.0, 130.0, 60.0]
    assert parse_dimensions("387×230×96mm") == [387.0, 230.0, 96.0]
    assert parse_dimensions("single") == []


def test_clean_text_strips_markup():
    assert clean_text("[[Intel|인텔]]") == "인텔"
    assert clean_text("'''굵게'''") == "굵게"
    assert clean_text("{{단위|10}} 정상") == "정상"


def test_numeric_helpers():
    assert is_numeric_value("42 mm") is True
    assert is_numeric_value("ATX") is False
    assert numeric_ratio(["10mm", "20mm", "ATX", ""]) == 2 / 3


def test_distinct_values():
    assert distinct_values(["ITX", "ATX ", "ATX", ""]) == ["ATX", "ITX"]
