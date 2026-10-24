"""Shared public product policy; explicit status and namespaces, never title substrings."""

from __future__ import annotations

import json
from pathlib import Path

CONTRACT = json.loads(Path(__file__).with_name("product_projection.json").read_text())


def public_product_document(title, wikitext="", status=None, *, namespace=0):
    if namespace != 0:
        return False
    prefix = str(title).replace("_", " ").split(":", 1)
    if len(prefix) == 2 and prefix[0].strip().casefold() in {
        name.casefold()
        for name in CONTRACT["document_policy"]["non_product_namespaces"]
    }:
        return False
    statuses = set(CONTRACT["document_policy"]["test_statuses"])
    if str(status or "").strip().casefold() in statuses:
        return False
    text = str(wikitext or "")
    if "<!-- sffwiki:filter-test -->" in text.casefold():
        return False
    import mwparserfromhell

    # These reserved document-status parameters also apply to template redirects.
    # Do not require canonical names: discovery and publication may not yet have
    # loaded the same alias set. Nowiki examples/comments remain excluded by AST.
    for template in mwparserfromhell.parse(text).filter_templates(recursive=True):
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
