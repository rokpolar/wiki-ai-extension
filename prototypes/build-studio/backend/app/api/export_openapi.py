"""Export Build Studio's OpenAPI schema as deterministic JSON (no live server needed).

Usage (from ``prototypes/build-studio/backend``)::

    python -m app.api.export_openapi            # print to stdout
    python -m app.api.export_openapi -o openapi.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fastapi.openapi.utils import get_openapi


def build_schema() -> dict:
    """Generate the schema from the router definitions without touching stores or the network."""
    from ..config import StudioSettings
    from ..adapters.storage import SqliteBuildStore
    from ..adapters.case_appearance import CaseAppearanceExtractor
    from ..adapters.sffwiki_adapter import SffwikiAdapter
    from .main import create_app

    settings = StudioSettings()
    adapter = SffwikiAdapter(settings, appearance_extractor=CaseAppearanceExtractor(Path(":memory:")))
    app = create_app(settings=settings, store=SqliteBuildStore(":memory:"), adapter=adapter)
    return get_openapi(title=app.title, version=app.version, openapi_version=app.openapi_version,
                       description=app.description, routes=app.routes)


def render(schema: dict) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-o", "--output", type=Path, help="write to this file instead of stdout")
    args = parser.parse_args(argv)
    text = render(build_schema())
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
