from facets import build_field_plan, compute_facets, item_attributes

ITEMS = [
    {
        "fields": {
            "사진": "a.jpg",
            "이름": "A",
            "부피": "8.5 L",
            "폼팩터": "ITX",
            "메인보드 호환": "ITX, mATX",
        }
    },
    {
        "fields": {
            "사진": "b.jpg",
            "이름": "B",
            "부피": "12 L",
            "폼팩터": "mATX",
            "메인보드 호환": "mATX",
        }
    },
    {
        "fields": {
            "사진": "c.jpg",
            "이름": "C",
            "부피": "20 L",
            "폼팩터": "ATX",
            "메인보드 호환": "ATX, mATX",
        }
    },
]


def test_plan_excludes_image_and_name():
    plan = build_field_plan(None, ITEMS, None)
    fields = {p["field"] for p in plan}
    assert "사진" not in fields
    assert "이름" not in fields
    assert "부피" in fields


def test_plan_infers_range_and_tags():
    plan = build_field_plan(None, ITEMS, None)
    by_field = {p["field"]: p for p in plan}
    assert by_field["부피"]["widget"] == "range"
    assert by_field["폼팩터"]["widget"] == "tags"


def test_override_forces_multi_tags():
    override = {"fields": {"메인보드 호환": {"widget": "tags", "multi": True}}}
    plan = build_field_plan(None, ITEMS, override)
    facets = compute_facets(plan, ITEMS)
    mb = next(f for f in facets if f["field"] == "메인보드 호환")
    values = {o["value"]: o["count"] for o in mb["options"]}
    assert values["mATX"] == 3
    assert values["ITX"] == 1
    assert values["ATX"] == 1


def test_compute_range_facet():
    plan = build_field_plan(
        None, ITEMS, {"fields": {"부피": {"widget": "range", "unit": "L"}}}
    )
    facets = compute_facets(plan, ITEMS)
    vol = next(f for f in facets if f["field"] == "부피")
    assert vol["min"] == 8.5
    assert vol["max"] == 20.0
    assert vol["unit"] == "L"


def test_hidden_widget_excluded():
    override = {"fields": {"폼팩터": {"widget": "hidden"}}}
    plan = build_field_plan(None, ITEMS, override)
    assert "폼팩터" not in {p["field"] for p in plan}
    facets = compute_facets(plan, ITEMS)
    assert "폼팩터" not in {f["field"] for f in facets}


def test_item_attributes():
    plan = build_field_plan(
        None, ITEMS, {"fields": {"메인보드 호환": {"widget": "tags", "multi": True}}}
    )
    attrs = item_attributes(plan, ITEMS[0]["fields"])
    assert attrs["num"]["부피"] == 8.5
    assert "ITX" in attrs["tags"]["메인보드 호환"]
    assert "mATX" in attrs["tags"]["메인보드 호환"]


def test_memory_tags_are_discovered_even_without_an_override():
    items = [
        {"fields": {"메모리 호환": value}}
        for value in ["DDR5 UDIMM, 2채널", "ddr5-7200MHz"]
    ]
    plan = build_field_plan(None, items, None)
    assert plan[0]["widget"] == "tags"
    facet = compute_facets(plan, items)[0]
    assert facet["options"] == [{"value": "DDR5", "count": 2}]
