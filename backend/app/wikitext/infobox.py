"""Find the first top-level template without changing historical matching rules."""

import mwparserfromhell

from app.core.titles import template_key


def find_template(wikitext, template):
    for node in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        if template_key(node.name) == template_key(template):
            return node
    return None


def infobox_params(wikitext, template):
    node = find_template(wikitext, template)
    return (
        {str(p.name).strip(): str(p.value).strip() for p in node.params if str(p.value).strip()}
        if node is not None
        else {}
    )
