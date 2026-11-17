"""Title keys preserve the original namespace, whitespace and case contracts."""


def title_key(title):
    return title.replace("_", " ").strip()


def _wiki_title(title):
    text = " ".join(title.replace("_", " ").split())
    return text[:1].upper() + text[1:]


def same_title(left, right):
    """Ignore only MediaWiki whitespace and first-letter normalization; other case differences
    identify different pages.
    """
    return _wiki_title(left) == _wiki_title(right)


# MediaWiki resolves {{틀:X}} and {{Template:X}} to the same page as {{X}}.
TEMPLATE_NAMESPACES = frozenset({"틀", "template"})


def template_name(name):
    """The template's page name: underscores and runs of spaces become one space and a
    leading template-namespace prefix is dropped. Other prefixes stay, because
    {{:X}} or {{사용자:X}} transclude a different page.
    """
    text = " ".join(str(name).replace("_", " ").split())
    prefix, sep, rest = text.partition(":")
    return rest.strip() if sep and prefix.strip().casefold() in TEMPLATE_NAMESPACES else text


def template_key(name):
    """One comparison rule for every template name in the code base."""
    return template_name(name).casefold()


def is_review_title(title, *, namespace=0):
    """A review subpage: namespace 0 and a path segment after the first is exactly 후기.

    People write reviews through Form:후기Form, so a review is never a product or an AI edit
    target. public_product_document repeats this expression inline because the shared policy
    must stay self-contained; keep the two the same.
    """
    if namespace != 0:
        return False
    return "후기" in str(title).replace("_", " ").split("/")[1:]


def has_review_list(wikitext):
    """{{후기 목록}} on a product page lists its reviews; the AI must keep it. Only a live
    transclusion counts, not one inside a comment or nowiki.
    """
    import mwparserfromhell

    templates = mwparserfromhell.parse(str(wikitext or "")).filter_templates(recursive=True)
    return any(template_key(str(template.name)) == "후기 목록" for template in templates)
