"""Find the first top-level template without changing historical matching rules."""

import mwparserfromhell

from app.core.titles import template_key


def find_template(wikitext, template):
    for node in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        if template_key(node.name) == template_key(template):
            return node
    return None


def params_of(node, *, keep_empty=True):
    """Stripped name -> stripped value for one template; later duplicates win. With
    keep_empty=False an empty duplicate is skipped, so it cannot hide an earlier value.
    """
    return {
        str(p.name).strip(): str(p.value).strip()
        for p in node.params
        if keep_empty or str(p.value).strip()
    }


def infobox_params(wikitext, template):
    node = find_template(wikitext, template)
    return params_of(node, keep_empty=False) if node is not None else {}
