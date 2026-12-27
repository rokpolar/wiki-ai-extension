from app.adapters.case_appearance import CaseAppearanceExtractor, extract_appearance_rules


def test_y70_stock_finishes(tmp_path):
    profile = extract_appearance_rules("hyte-y70", "HYTE Y70", "black, white")
    finishes = {finish.id: finish for finish in profile.finishes}
    assert [finish.label for finish in profile.finishes] == [
        "Snow White", "Panda", "Pitch Black", "Black Cherry",
        "Matcha", "Strawberry Milk", "Taro Milk", "Blueberry Milk",
    ]
    assert {key for key, f in finishes.items() if f.isTwoTone} == {"panda", "black-cherry"}
    assert finishes["panda"].albedoHex == finishes["snow-white"].albedoHex
    assert finishes["panda"].secondaryHex == finishes["black-cherry"].secondaryHex
    assert all(f.isTwoTone == (f.albedoHex != f.secondaryHex) for f in finishes.values())
    extractor = CaseAppearanceExtractor(tmp_path / "colors.db")
    assert extractor.extract("hyte-y70", "HYTE Y70") == profile


def test_y70_finishes_do_not_override_other_cases():
    profile = extract_appearance_rules("hyte-y70-touch-infinite", "HYTE Y70 touch infinite", "white")
    assert [f.id for f in profile.finishes] == ["e-white"]
