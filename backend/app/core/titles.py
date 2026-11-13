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
