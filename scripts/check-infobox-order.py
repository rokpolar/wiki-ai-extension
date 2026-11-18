"""Compare each category's infobox order with the wiki templates' TemplateData.

    python scripts/check-infobox-order.py --site-root ~/wiki-filter-extension          # compare
    python scripts/check-infobox-order.py --site-root ~/wiki-filter-extension --write  # refresh fixture

The templates live in the separate site repository (rokpolar/sffwiki) under
infra/sffwiki/pages/. They are read from a commit (default HEAD), never the working tree,
so the fixture names exactly what it was taken from. CI checks the plugin against the
fixture; this script checks the fixture against the site repository.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "backend/tests/fixtures/sffwiki_param_order.json"
sys.path.insert(0, str(ROOT / "backend"))

from app.products.schema import CATEGORIES  # noqa: E402


def git(site, *args):
    return subprocess.run(
        ["git", "-C", str(site), *args], check=True, capture_output=True, text=True
    ).stdout


def wiki_orders(site, commit):
    orders = {}
    for category, spec in CATEGORIES.items():
        page = f"{commit}:infra/sffwiki/pages/Template_{spec['template']}.wikitext"
        found = re.search(r"<templatedata>(.*?)</templatedata>", git(site, "show", page), re.S)
        data = json.loads(found[1])
        orders[category] = data.get("paramOrder") or list(data["params"])
    return orders


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site-root", required=True, type=Path)
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--write", action="store_true", help="rewrite the fixture")
    args = parser.parse_args()
    commit = git(args.site_root, "rev-parse", args.commit).strip()
    fixture = {"sffwiki_commit": commit, "categories": wiki_orders(args.site_root, commit)}
    if args.write:
        FIXTURE.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n")
        print(f"wrote {FIXTURE.relative_to(ROOT)} from sffwiki {commit[:12]}")
        return 0
    stored = json.loads(FIXTURE.read_text())
    if stored["categories"] != fixture["categories"]:
        changed = sorted(
            name
            for name in fixture["categories"]
            if stored["categories"].get(name) != fixture["categories"][name]
        )
        print(f"TemplateData order changed since {stored['sffwiki_commit'][:12]}: {changed}")
        print("Rerun with --write, then align each category's schema.py infobox tuple.")
        return 1
    print(f"Fixture matches sffwiki {commit[:12]} for {len(fixture['categories'])} categories")
    return 0


if __name__ == "__main__":
    sys.exit(main())
