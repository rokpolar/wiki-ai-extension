"""Title keys preserve the original namespace, whitespace and case contracts."""


def title_key(title):
    return title.replace("_", " ").strip()


def template_key(name):
    return str(name).strip().replace("_", " ").split(":", 1)[-1].strip().casefold()
