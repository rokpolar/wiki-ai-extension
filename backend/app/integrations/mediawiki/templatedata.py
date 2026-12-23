"""Fetch TemplateData, normalize parameter definitions and cache them briefly in Redis."""

from __future__ import annotations

import json
import logging

import redis

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.integrations.mediawiki.site import readonly_site

logger = logging.getLogger(__name__)

# Maximum number of titles in one TemplateData request.
_BATCH_SIZE = 50
# Cache marker for absent TemplateData.


def strip_template_namespace(title: str) -> str:
    """Remove the localized or English template namespace prefix."""
    return title.split(":", 1)[1] if ":" in title else title


def _template_title(template_name: str) -> str:
    if template_name.startswith(("Template:", "틀:")):
        return template_name
    return f"Template:{template_name}"


def _localize(value) -> str:
    """Normalize a multilingual TemplateData object ({ko: ..., en: ...}) or string to one
    string.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("ko", "ko-kr", "en", "en-us"):
            if value.get(key):
                return value[key]
        return next((v for v in value.values() if isinstance(v, str) and v), "")
    return ""


def _normalize(page_data: dict) -> dict | None:
    """Normalize an API page entry to {description, params, param_order}."""
    if page_data.get("missing"):
        return None
    raw_params = page_data.get("params") or {}
    if not raw_params:
        return None
    params = {
        name: {
            "label": _localize(param.get("label")),
            "description": _localize(param.get("description")),
            "required": bool(param.get("required")),
            "suggested": bool(param.get("suggested")),
            "type": param.get("type") or "unknown",
            "default": _localize(param.get("default")),
            "aliases": param.get("aliases", []),
        }
        for name, param in raw_params.items()
    }
    return {
        "description": _localize(page_data.get("description")),
        "params": params,
        "param_order": page_data.get("paramOrder") or list(params.keys()),
    }


def _fetch_batch(names: list[str]) -> dict[str, dict | None]:
    titles = {_template_title(name): name for name in names}
    result = readonly_site().api(
        "templatedata",
        titles="|".join(titles),
        redirects=1,
        includeMissingTitles=1,
    )
    # Map redirected/normalized titles back to requested names.
    renamed: dict[str, str] = {}
    for mapping in (result.get("normalized") or []) + (result.get("redirects") or []):
        renamed[mapping["to"]] = renamed.get(mapping["from"], mapping["from"])

    found: dict[str, dict | None] = dict.fromkeys(names)
    for page in (result.get("pages") or {}).values():
        requested_title = renamed.get(page.get("title", ""), page.get("title", ""))
        if name := titles.get(requested_title):
            found[name] = _normalize(page)
    return found


def get_templates_data(names: list[str]) -> dict[str, dict | None]:
    """Fetch TemplateData in batches; use cached entries and request only missing ones."""
    client = get_redis()
    ttl = settings.TEMPLATEDATA_CACHE_SEC
    unique = list(dict.fromkeys(n for n in names if n))
    result: dict[str, dict | None] = {}

    cached: list = []
    if unique and ttl:
        try:
            cached = client.mget([keys.templatedata(name) for name in unique])
        except redis.RedisError as exc:
            # Fetch directly from the Wiki if Redis is unavailable, including standalone scripts.
            logger.warning("TemplateData 캐시 조회 실패: %s", exc)
            ttl = 0
    missing = []
    for name, raw in zip(unique, cached or [None] * len(unique), strict=True):
        if raw is None:
            missing.append(name)
        else:
            result[name] = json.loads(raw)

    for start in range(0, len(missing), _BATCH_SIZE):
        batch = missing[start : start + _BATCH_SIZE]
        try:
            fetched = _fetch_batch(batch)
        except Exception as exc:
            logger.warning("TemplateData 조회 실패 (%s): %s", ", ".join(batch), exc)
            result.update(dict.fromkeys(batch))
            continue
        result.update(fetched)
        if ttl:
            try:
                pipe = client.pipeline()
                for name, data in fetched.items():
                    pipe.setex(keys.templatedata(name), ttl, json.dumps(data, ensure_ascii=False))
                pipe.execute()
            except redis.RedisError as exc:
                # The fetched result is still good; stop caching for the rest of this call.
                logger.warning("TemplateData 캐시 저장 실패: %s", exc)
                ttl = 0
    return result


def get_template_data(template_name: str) -> dict | None:
    """Return one template's TemplateData, or None when absent or unavailable."""
    if not template_name:
        return None
    return get_templates_data([template_name]).get(template_name)


def list_template_names(limit: int = 500) -> list[str]:
    """List non-redirect template names in namespace 10."""
    site = readonly_site()
    names: list[str] = []
    apcontinue: str | None = None
    while len(names) < limit:
        params: dict = {
            "list": "allpages",
            "apnamespace": 10,
            "aplimit": min(500, limit - len(names)),
            "apfilterredir": "nonredirects",
        }
        if apcontinue:
            params["apcontinue"] = apcontinue
        result = site.get("query", **params)
        names.extend(
            strip_template_namespace(p["title"]) for p in result["query"].get("allpages", [])
        )
        apcontinue = result.get("continue", {}).get("apcontinue")
        if not apcontinue:
            break
    return sorted(set(names), key=str.casefold)
