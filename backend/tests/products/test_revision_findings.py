"""Each review finding on revision pages, reproduced as its reviewer described it."""

from tests.products.test_revision_infoboxes import (
    BODY,
    CASE,
    DOCUMENT,
    TITLE,
    check,
    codes_of,
    infobox,
    legacy_with,
    projection_of,
    snapshot_of,
)

# ─── a page with one infobox behaves as it always did ──────────────────────


def test_an_older_page_may_name_revisions_rev_a_and_a(wiki):
    # R4-13: names that one infobox per revision could not tell apart are distinct here.
    def names(data):
        for revision, (name, hardware) in zip(
            data["revisions"], (("Rev. A", "Original"), ("A", "Refresh")), strict=True
        ):
            revision.update(name=name, hardware_revision=hardware)

    legacy = legacy_with(wiki, names)
    wiki.pages[TITLE] = snapshot_of(legacy)
    revised = check(wiki, legacy.replace("소형 케이스이다.", "작은 케이스이다."))
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert [r["name"] for r in projection_of(revised)["revisions"]] == ["Rev. A", "A"]


def test_a_source_for_rev_a_is_asked_about_on_a_page_for_hardware_revision_a(wiki):
    # R4-13: one infobox compares hardware revisions as identities, so Rev. A is not A.
    title = f"{TITLE} A"
    source = {
        **DOCUMENT,
        "applies_to": {"model": CASE["model"], "hardware_revision": "Rev. A"},
    }
    text = infobox("", 부피="9.95 L").replace(f"|이름={TITLE}", f"|이름={title}") + BODY
    checked = check(wiki, text, [source], title=title, product={**CASE, "hardware_revision": "A"})
    assert codes_of(checked, "questions") == ["revision_conflict"]
