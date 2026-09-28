"""seed_manifest.yaml 로드 및 도메인 병합."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from app.core.config import settings


def manifest_path() -> Path:
    if settings.BOT_MANIFEST_PATH.strip():
        return Path(settings.BOT_MANIFEST_PATH)
    return Path(__file__).resolve().parent / "seed_manifest.yaml"


def load_manifest() -> dict[str, Any]:
    path = manifest_path()
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def trusted_domains_for_source(source: dict, manifest: dict) -> list[str]:
    template = source.get("template", "")
    domains = list(source.get("trusted_domains") or [])
    domains.extend((manifest.get("template_domains") or {}).get(template, []))
    domains.extend((manifest.get("defaults") or {}).get("trusted_domains", []))
    seen: set[str] = set()
    result: list[str] = []
    for domain in domains:
        d = domain.strip().lower().lstrip(".")
        if d and d not in seen:
            seen.add(d)
            result.append(d)
    return result
