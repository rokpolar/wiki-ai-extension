"""Shared public product policy; explicit status and namespaces, never title substrings."""

from __future__ import annotations

import json
from pathlib import Path

CONTRACT = json.loads(Path(__file__).with_name("product_projection.json").read_text())


def is_review_title(title, *, namespace=0):
    """A review subpage: namespace 0 and a path segment after the first is exactly 후기.

    People write reviews through Form:후기Form, so a review is never a product or an AI edit
    target. The shared policy and the application copy must stay identical.
    """
    if namespace != 0:
        return False
    return "후기" in [part.strip() for part in str(title).replace("_", " ").split("/")[1:]]


def public_product_document(title, wikitext="", status=None, *, namespace=0):
    if namespace != 0:
        return False
    prefix = str(title).replace("_", " ").split(":", 1)
    if len(prefix) == 2 and prefix[0].strip().casefold() in {
        name.casefold()
        for name in CONTRACT["document_policy"]["non_product_namespaces"]
    }:
        return False
    if is_review_title(title):
        return False
    statuses = set(CONTRACT["document_policy"]["test_statuses"])
    if str(status or "").strip().casefold() in statuses:
        return False
    text = str(wikitext or "")
    if "<!-- sffwiki:filter-test -->" in text.casefold():
        return False
    import mwparserfromhell

    # Inspect the first product infobox, including an alias inside a wrapper.
    # Nested/body examples must not change the status of that infobox.
    templates = mwparserfromhell.parse(text).filter_templates(recursive=True)
    names = {spec["template"].casefold() for spec in CONTRACT["categories"].values()}
    boxes = [
        template
        for template in templates
        if str(template.name).strip().replace("_", " ").split(":")[-1].strip().casefold() in names
        or any(str(p.name).strip() in {"이름", "제품명"} for p in template.params)
    ]
    if not boxes:
        # An unknown redirect may expose only the reserved status parameters.
        boxes = [
            template
            for template in templates
            if any(
                str(p.name).strip().casefold()
                in {"문서 상태", "document_status", "테스트 문서", "filter_test"}
                for p in template.params
            )
        ]
    for template in boxes[:1]:
        for parameter in template.params:
            key = str(parameter.name).strip().casefold()
            value = str(parameter.value).strip().casefold()
            if key in {"문서 상태", "document_status"} and value in statuses:
                return False
            if key in {"테스트 문서", "filter_test"} and value in {
                "1",
                "true",
                "yes",
                "예",
            }:
                return False
    return True
