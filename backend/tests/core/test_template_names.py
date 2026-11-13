"""Every template-name comparison uses one rule (core.titles.template_key)."""

import pytest

from app.audit.checks import _name as audit_name
from app.core.titles import template_key, template_name
from app.policy.validate import validate_draft
from app.products.infobox import category_for_template
from app.products.match import score_candidate
from app.wikitext.infobox import find_template


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("CPU", "CPU"),
        (" 틀:CPU ", "CPU"),
        ("Template:CPU", "CPU"),
        ("template : CPU", "CPU"),
        ("CPU_쿨러", "CPU 쿨러"),
        ("틀:CPU__쿨러", "CPU 쿨러"),
        # Other prefixes transclude a different page and must not look like the template.
        (":CPU", ":CPU"),
        ("사용자:Alice/CPU", "사용자:Alice/CPU"),
        ("Module:A:B", "Module:A:B"),
    ],
)
def test_template_name_drops_only_the_template_namespace(raw, name):
    assert template_name(raw) == name
    assert template_key(raw) == name.casefold()


@pytest.mark.parametrize("written", ["CPU", "cpu", "틀:CPU", "Template:CPU", "틀:cpu"])
def test_every_reader_recognizes_the_same_spellings(written):
    text = f"{{{{{written}|이름=Intel Core i5-12400|제조사=Intel}}}}\n== 개요 ==\n본문"
    assert category_for_template(written) == "cpu"
    assert find_template(text, "CPU") is not None
    assert audit_name(find_template(text, "CPU")) == template_name(written)
    scored = score_candidate(
        {"page_title": "Intel Core i5-12400", "wikitext": text},
        product_name="Core i5-12400",
        manufacturer="Intel",
    )
    assert scored and scored["title_identity_match"]


@pytest.mark.parametrize("written", [":CPU", "사용자:Alice/CPU"])
def test_other_namespaces_are_not_the_template(written):
    assert category_for_template(written) is None
    assert find_template(f"{{{{{written}|이름=x}}}}", "CPU") is None


def test_validation_reads_a_namespaced_infobox():
    # Before the shared rule, {{틀:CPU}} was read by lookups but skipped by validation.
    text = "{{틀:CPU|이름=A|사진=https://example.com/a.png}}\n== 개요 ==\n본문이다. 두 문장이다."
    codes = {
        i["code"] for i in validate_draft(text, template_name="CPU", image_param="사진")["errors"]
    }
    assert "infobox_image_not_filename" in codes
