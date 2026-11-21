"""One model page, several hardware revisions, one complete infobox per revision."""

from app.products.revision_boxes import (
    BoxKind,
    BoxProblem,
    common_view,
    label_hardware_revision,
    page_boxes,
    revision_id,
    revision_key,
    revision_views,
    split_common,
)


def box(name="Example Case", label="", maker="Example", extra=""):
    version = f"|버전={label}\n" if label else ""
    return f"{{{{Case\n|이름={name}\n{version}|제조사={maker}\n{extra}}}}}\n"


# ─── the shared rule set ───────────────────────────────────────────────────


def test_page_kinds():
    assert page_boxes("본문만 있다.").kind is BoxKind.NONE
    assert page_boxes(box()).kind is BoxKind.SINGLE
    two = page_boxes(box(label="Rev. A") + box(label="Rev. B"))
    assert two.kind is BoxKind.REVISIONS and [b.label for b in two.boxes] == ["Rev. A", "Rev. B"]
    assert page_boxes(box(label="Rev. A")).kind is BoxKind.REVISIONS


def test_page_problems_name_every_rule_that_fails():
    def problems(text):
        found = page_boxes(text)
        assert found.kind is BoxKind.INVALID
        return set(found.problems)

    assert problems(box() + box(label="Rev. B")) == {BoxProblem.LABEL_REQUIRED}
    assert problems(box(label="Rev. A") + box(label="rev.a")) == {BoxProblem.DUPLICATE}
    assert problems(box(label="Rev. A") + box(name="Other Case", label="Rev. B")) == {
        BoxProblem.UNRELATED
    }
    assert problems(box(label="Rev. A") + box(maker="Other", label="Rev. B")) == {
        BoxProblem.UNRELATED
    }
    assert problems(
        box(label="Rev. A") + box(label="Rev. B", extra="|정규화 사양=<nowiki>{}</nowiki>\n")
    ) == {BoxProblem.PROJECTION_OUTSIDE_FIRST}
    other = "{{PSU\n|이름=Example Case\n|버전=Rev. B\n|제조사=Example\n}}"
    assert problems(box(label="Rev. A") + other) == {BoxProblem.UNRELATED}


def test_only_boxes_of_the_asked_category_count():
    text = box(label="Rev. A") + box(label="Rev. B") + "{{PSU|이름=Unrelated PSU}}"
    assert page_boxes(text, "case").kind is BoxKind.REVISIONS
    assert page_boxes(text).kind is BoxKind.INVALID


def test_a_key_is_common_only_when_every_box_states_it_identically():
    a = {"volume": {"value": 9.9}, "weight": {"value": 1}, "cores": {"value": 4}}
    b = {"volume": {"value": 10.5}, "weight": {"value": 1}}
    common, per_box = split_common([a, b])
    assert common == {"weight": {"value": 1}}
    assert per_box == [
        {"volume": {"value": 9.9}, "cores": {"value": 4}},
        {"volume": {"value": 10.5}},
    ]
    # Configurations split the same way, by (name, condition).
    default = {"name": "기본", "condition": "", "gpu_max_length": {"value": 300}}
    tall = {"name": "기본", "condition": "", "gpu_max_length": {"value": 330}}
    common, per_box = split_common([{("기본", ""): default}, {("기본", ""): tall}])
    assert common == {} and [list(rows) for rows in per_box] == [[("기본", "")], [("기본", "")]]


def test_revision_identity():
    assert revision_key("Rev. A") == revision_key("rev.a") == "reva"
    assert revision_id("case:example:model", "Rev. A") == "case:example:model@reva"
    assert label_hardware_revision("Rev. A") == "A"
    assert label_hardware_revision("V2") == "2"
    assert label_hardware_revision("Reverse") == "Reverse"
    assert label_hardware_revision("초기형") == "초기형"


def test_views_tag_each_fact_with_the_scope_it_holds_for():
    record = {
        "product_id": "case:example:model",
        "fields": {"material": {"value": "Aluminum", "source_ids": ["s0"]}},
        "configurations": [],
        "revisions": [
            {
                "name": "Rev. A",
                "hardware_revision": "A",
                "fields": {"volume": {"value": 9.9, "source_ids": ["s1"]}},
                "configurations": [],
            },
            {
                "name": "Rev. B",
                "hardware_revision": "B",
                "fields": {"volume": {"value": 10.5, "source_ids": ["s2"]}},
                "configurations": [],
            },
        ],
    }
    views = revision_views(record)
    assert [v["revision_id"] for v in views] == ["case:example:model@a", "case:example:model@b"]
    assert views[1]["fields"]["volume"] == {
        "value": 10.5,
        "source_ids": ["s2"],
        "scope": "revision",
    }
    assert views[1]["fields"]["material"]["scope"] == "common"
    assert views[0]["source_ids"] == ["s0", "s1"]
    assert "volume" not in common_view(record)["fields"]
    assert common_view(record)["fields"]["material"]["scope"] == "common"
