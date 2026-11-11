"""Synthetic form and index pages for the isolated native validation wiki."""

from app.products.format_contract import CARGO_DEFERRED, form_input
from app.products.infobox import template_params
from app.products.schema import CATEGORIES


def plan_pages(snapshot_for):
    pages = {
        "틀:제품 색인": "<noinclude>{{#cargo_declare:_table=SFFProductIndex|Template=String|Category=String|PageRevision=Integer}}</noinclude>"
    }
    for category, schema in CATEGORIES.items():
        name = schema["template"]
        title = "틀:" + name
        old = snapshot_for(title)
        hook = "<!-- sffwiki:native-index -->"
        if old.exists and hook not in old.wikitext and category not in CARGO_DEFERRED:
            store = (
                "<includeonly>{{#ifeq:{{NAMESPACENUMBER}}|0|{{#cargo_store:_table=SFFProductIndex|Template="
                + name
                + "|Category="
                + category
                + "|PageRevision={{REVISIONID}}}}}}</includeonly>"
            )
            pages[title] = (
                hook
                + "\n<noinclude>{{#cargo_attach:_table=SFFProductIndex}}</noinclude>\n<includeonly>{{#default_form:SFFWiki "
                + name
                + "}}</includeonly>\n"
                + store
                + "\n"
                + old.wikitext
            )
        form = [
            "<noinclude>위키 인포박스 편집 양식입니다.</noinclude><includeonly>",
            "{{{for template|" + name + "}}}",
        ]
        for param in template_params(category):
            control = form_input(category, param)
            if control == "hidden":
                form.append("{{{field|" + param + "|hidden}}}")
                continue  # Preserve metadata without exposing derived JSON as a human input.
            form.extend(
                ["; " + param, "{{{field|" + param + "|input type=" + control + "}}}"]
            )
        form.extend(
            [
                "{{{end template}}}",
                "{{{standard input|free text|rows=20}}}",
                "{{{standard input|save}}}",
                "{{{standard input|preview}}}",
                "</includeonly>",
            ]
        )
        pages["Form:SFFWiki " + name] = "\n".join(form)
    return pages
