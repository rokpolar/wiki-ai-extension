#!/usr/bin/env python3
"""Read-only inventory for the SFFWiki public-launch cutover (stage 2).

The script only reads the seed, the fallback catalog, a SQLite file, a
submissions directory, an optional local RAG snapshot, and, when asked, the
MediaWiki API (HTTP GET). It never writes those sources, never POSTs to the
wiki, and never creates or migrates a database.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SEED = ROOT / "prototypes/build-studio/backend/data/sffwiki_seed.json"
DEFAULT_CATALOG = ROOT / "prototypes/build-studio/src/engine/domain/hardwareCatalog.ts"
DEFAULT_DB = ROOT / "prototypes/build-studio/backend/data/studio_builds.db"
DEFAULT_SUBMISSIONS = ROOT / "prototypes/build-studio/backend/data/submissions"
DEFAULT_RAG = ROOT / "outputs/rag"

# Development stand-ins. They match prototypes/build-studio/backend/tests/fixtures_dev_parts.py.
RETIRED_PART_IDS: tuple[str, ...] = (
    "asrock-b850i",
    "msi-b650i-edge",
    "gigabyte-b850i-aorus",
    "ripjaws-s5-lp",
    "vengeance-ddr5-white",
    "rtx-5080-fe",
    "inno3d-5070ti-x3",
    "custom-5080-320",
    "sf850",
    "sf750-silver",
    "phanteks-glacier-240",
    "arctic-lf3-240",
    "ek-nucleus-120",
    "nf-a12x25-black",
    "nf-a9x14-black",
    "dual-nf-a9x25",
)
GENERIC_GLB_IDS: tuple[str, ...] = ("matx-b850m", "atx-x870e", "tfx-500w")
ACTIVE_SUBMISSION_STATUSES = frozenset({"pending", "approved"})
PRESERVE_EXACT_TITLES = frozenset({"대문", "Main Page"})
PRESERVE_HINTS = ("안내", "정책", "동음이의", "목록", "도움말")
USER_AGENT = "sffwiki-launch-inventory/1.0 (read-only)"
FetchJson = Callable[[str, dict[str, str]], dict[str, Any]]


def mediawiki_key(title: str) -> str:
    """MediaWiki identity: underscores become spaces, and only the first character is case-folded."""
    collapsed = " ".join(title.replace("_", " ").split())
    if not collapsed:
        return ""
    return collapsed[0].upper() + collapsed[1:]


def connect_readonly(path: Path) -> sqlite3.Connection:
    """Open SQLite in read-only URI mode. A missing file raises FileNotFoundError."""
    if not path.is_file():
        raise FileNotFoundError(path)
    uri = "file:" + quote(path.resolve().as_posix()) + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.execute("PRAGMA query_only=ON")
    return connection


def _table_names(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {row[0] for row in rows}


def _safe_ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"unexpected table name: {name}")
    return name


def load_seed(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("seed root must be an object")
    data.setdefault("cases", [])
    data.setdefault("parts", [])
    data.setdefault("adapters", [])
    return data


def _literal_catalog_items(text: str) -> dict[str, dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {}
    for part in re.split(r"\n  \{", text)[1:]:
        body = part.split("\n  }", 1)[0]
        id_match = re.search(r"\bid:\s*['\"]([^'\"]+)['\"]", body)
        if not id_match or id_match.start() > 80:
            continue
        wiki_match = re.search(r"\bwikiTitle:\s*['\"]([^'\"]*)['\"]", body)
        category_match = re.search(r"\bcategory:\s*['\"]([^'\"]+)['\"]", body)
        wiki = wiki_match.group(1).strip() if wiki_match and wiki_match.group(1).strip() else None
        items[id_match.group(1)] = {
            "wikiTitle": wiki,
            "category": category_match.group(1) if category_match else None,
            "source": "literal",
        }
    return items


def parse_hardware_catalog(
    text: str, seed_parts: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Resolve fallback part ids and wikiTitle values from hardwareCatalog.ts.

    The current catalog assigns HARDWARE_CATALOG from the whole seed `parts`
    array. Older drafts inlined objects and imported only the generic GLBs.
    Literal objects, when present, override the derived wikiTitle.
    """
    assignment = re.search(r"export const HARDWARE_CATALOG\b[^=]*=\s*(.+?);", text, re.S)
    expression = assignment.group(1) if assignment else ""
    derives_all = (
        "seedParts" in expression and ".map(" in expression and ".filter(" not in expression
    )
    filtered_ids: list[str] = []
    if "seedParts" in expression and ".filter(" in expression:
        head = expression.split(".map", 1)[0]
        filtered_ids = re.findall(r"['\"]([^'\"]+)['\"]", head)

    by_seed = {part["id"]: part for part in seed_parts}
    catalog: dict[str, dict[str, Any]] = {}
    if derives_all:
        for part in seed_parts:
            catalog[part["id"]] = {
                "wikiTitle": part.get("wikiTitle") or None,
                "category": part.get("category"),
                "source": "seed",
            }
    else:
        for part_id in filtered_ids:
            part = by_seed.get(part_id)
            if not part:
                continue
            catalog[part_id] = {
                "wikiTitle": part.get("wikiTitle") or None,
                "category": part.get("category"),
                "source": "seed-filter",
            }
    for part_id, item in _literal_catalog_items(text).items():
        catalog[part_id] = item

    mode = "full-seed-parts" if derives_all else "literals"
    if filtered_ids and not derives_all:
        mode = "filtered-seed-plus-literals" if _literal_catalog_items(text) else "filtered-seed"
    return catalog, {
        "mode": mode,
        "derives_all_seed_parts": derives_all,
        "filtered_ids": filtered_ids,
        "literal_count": len(_literal_catalog_items(text)),
    }


def _is_generic(part: dict[str, Any]) -> bool:
    return bool(part.get("isGeneric")) or part.get("id") in GENERIC_GLB_IDS


def _choose_primary(part_ids: list[str]) -> str:
    for part_id in part_ids:
        if "white" not in part_id:
            return part_id
    return part_ids[0]


def canonical_documents(seed: dict[str, Any]) -> list[dict[str, Any]]:
    """Commercial GLB SKUs grouped by shared wikiTitle. Generic GLBs stay out."""
    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def absorb(kind: str, item: dict[str, Any]) -> None:
        if kind == "part" and _is_generic(item):
            return
        title = item.get("wikiTitle")
        glb = item.get("glbUrl")
        if not title or not glb:
            return
        slot = grouped.get(title)
        if slot is None:
            slot = {
                "canonicalTitle": title,
                "category": "case" if kind == "case" else item.get("category"),
                "partIds": [],
                "wikiAliases": [],
                "glbFiles": [],
            }
            grouped[title] = slot
            order.append(title)
        slot["partIds"].append(item["id"])
        for alias in item.get("wikiAliases") or []:
            if alias and alias not in slot["wikiAliases"] and alias != title:
                slot["wikiAliases"].append(alias)
        for url in (item.get("glbUrl"), item.get("radiatorGlbUrl")):
            if url and url not in slot["glbFiles"]:
                slot["glbFiles"].append(url)

    for case in seed.get("cases") or []:
        absorb("case", case)
    for part in seed.get("parts") or []:
        absorb("part", part)

    documents = []
    for title in order:
        slot = grouped[title]
        primary = _choose_primary(slot["partIds"])
        documents.append(
            {
                "canonicalTitle": title,
                "category": slot["category"],
                "primaryPartId": primary,
                "variantPartIds": [part_id for part_id in slot["partIds"] if part_id != primary],
                "wikiAliases": slot["wikiAliases"],
                "glbFiles": slot["glbFiles"],
                "skuCount": len(slot["partIds"]),
            }
        )
    return documents


def compare_catalogs(
    seed: dict[str, Any], catalog: dict[str, dict[str, Any]], meta: dict[str, Any]
) -> dict[str, Any]:
    seed_parts = {part["id"]: part for part in seed.get("parts") or []}
    seed_ids = set(seed_parts)
    catalog_ids = set(catalog)
    missing_wiki = []
    conflicts = []
    for part_id in sorted(seed_ids & catalog_ids):
        seed_title = seed_parts[part_id].get("wikiTitle") or None
        catalog_title = catalog[part_id].get("wikiTitle") or None
        if seed_title == catalog_title:
            continue
        if catalog_title is None and seed_title:
            missing_wiki.append({"id": part_id, "seedWikiTitle": seed_title})
        else:
            conflicts.append(
                {
                    "id": part_id,
                    "seedWikiTitle": seed_title,
                    "catalogWikiTitle": catalog_title,
                }
            )
    only_seed = sorted(seed_ids - catalog_ids)
    only_catalog = sorted(catalog_ids - seed_ids)
    return {
        "mode": meta["mode"],
        "seed_part_count": len(seed_ids),
        "catalog_part_count": len(catalog_ids),
        "ids_only_in_seed": only_seed,
        "ids_only_in_catalog": only_catalog,
        "wiki_title_missing_in_catalog": missing_wiki,
        "wiki_title_mismatch": conflicts,
        "mismatch_count": len(only_seed) + len(only_catalog) + len(missing_wiki) + len(conflicts),
        "cases_outside_part_fallback": [case["id"] for case in seed.get("cases") or []],
    }


def _retired_hits(values: list[str]) -> list[str]:
    retired = set(RETIRED_PART_IDS)
    return sorted({value for value in values if value in retired})


def _selection_ids(payload: dict[str, Any]) -> list[str]:
    found: list[str] = []
    selection = payload.get("selection")
    if isinstance(selection, dict):
        found.extend(value for value in selection.values() if isinstance(value, str) and value)
    finishes = payload.get("partFinishes")
    if isinstance(finishes, dict):
        found.extend(key for key in finishes if isinstance(key, str) and key)
    return found


def scan_saved_builds(connection: sqlite3.Connection | None) -> dict[str, Any]:
    by_id = {part_id: {"buildCount": 0, "buildIds": []} for part_id in RETIRED_PART_IDS}
    result: dict[str, Any] = {
        "table_present": False,
        "total_builds": 0,
        "affected_builds": 0,
        "parse_errors": 0,
        "by_id": by_id,
    }
    if connection is None or "studio_builds" not in _table_names(connection):
        return result
    result["table_present"] = True
    rows = connection.execute("SELECT id, payload FROM studio_builds").fetchall()
    result["total_builds"] = len(rows)
    affected = 0
    for build_id, raw in rows:
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            result["parse_errors"] += 1
            continue
        if not isinstance(payload, dict):
            result["parse_errors"] += 1
            continue
        hits = _retired_hits(_selection_ids(payload))
        if not hits:
            continue
        affected += 1
        for part_id in hits:
            bucket = by_id[part_id]
            bucket["buildCount"] += 1
            bucket["buildIds"].append(build_id)
    result["affected_builds"] = affected
    return result


def _submission_record(raw: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _file_index(submissions_dir: Path) -> dict[str, Any]:
    if not submissions_dir.is_dir():
        return {"directory_present": False, "files": []}
    files = []
    for folder in ("pending", "approved"):
        base = submissions_dir / folder
        if not base.is_dir():
            continue
        for path in sorted(base.iterdir()):
            if not path.is_file():
                continue
            files.append(
                {
                    "folder": folder,
                    "name": path.name,
                    "bytes": path.stat().st_size,
                    "suffix": path.suffix.lower(),
                }
            )
    return {"directory_present": True, "files": files}


def _match_submission_file(record_id: str, files: list[dict[str, Any]]) -> list[str]:
    names = []
    pending_name = f"{record_id}.glb"
    approved_prefix = f"{record_id}_"
    for item in files:
        if item["folder"] == "pending" and item["name"] == pending_name:
            names.append(f"pending/{item['name']}")
        elif item["folder"] == "approved" and item["name"].startswith(approved_prefix):
            names.append(f"approved/{item['name']}")
    return names


def scan_submissions(
    connection: sqlite3.Connection | None,
    submissions_dir: Path,
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    exact, folded = _title_indexes(documents)
    file_info = _file_index(submissions_dir)
    status_counts: dict[str, int] = defaultdict(int)
    rows_out = []
    parse_errors = 0
    table_present = connection is not None and "studio_model_submissions" in _table_names(
        connection
    )
    if table_present and connection is not None:
        fetched = connection.execute(
            "SELECT id, status, payload FROM studio_model_submissions"
        ).fetchall()
        for row_id, status, raw in fetched:
            status_counts[status or ""] += 1
            payload = _submission_record(raw)
            if payload is None:
                parse_errors += 1
                continue
            if status not in ACTIVE_SUBMISSION_STATUSES:
                continue
            part_id = payload.get("partId") or None
            wiki_title = payload.get("wikiTitle") or ""
            wiki_url = payload.get("wikiUrl") or ""
            published = payload.get("publishedGlbUrl") or ""
            local_files = _match_submission_file(
                str(payload.get("id") or row_id), file_info["files"]
            )
            title_key = mediawiki_key(wiki_title) if wiki_title else ""
            canonical_hit = bool(title_key) and (title_key in exact or title_key in folded[0])
            retired = isinstance(part_id, str) and part_id in RETIRED_PART_IDS
            generic = isinstance(part_id, str) and part_id in GENERIC_GLB_IDS
            rows_out.append(
                {
                    "id": payload.get("id") or row_id,
                    "status": status,
                    "partId": part_id,
                    "wikiTitle": wiki_title,
                    "wikiUrl": wiki_url,
                    "category": payload.get("category"),
                    "publishedGlbUrl": published or None,
                    "publishedPreviewUrl": payload.get("publishedPreviewUrl") or None,
                    "fileName": payload.get("fileName"),
                    "sha256": payload.get("sha256"),
                    "localFiles": local_files,
                    "r2Linked": bool(published) and published.startswith("http"),
                    "retiredPart": retired,
                    "genericPart": generic,
                    "canonicalTitleMatch": title_key in exact,
                    "aliasMatch": title_key in folded[0],
                    "isolationCandidate": retired or generic or not canonical_hit,
                }
            )
    linked_names = {name for row in rows_out for name in row["localFiles"]}
    orphans = [
        f"{item['folder']}/{item['name']}"
        for item in file_info["files"]
        if f"{item['folder']}/{item['name']}" not in linked_names and item["suffix"] == ".glb"
    ]
    return {
        "table_present": table_present,
        "directory_present": file_info["directory_present"],
        "status_counts": dict(status_counts),
        "active_count": len(rows_out),
        "pending_count": sum(1 for row in rows_out if row["status"] == "pending"),
        "approved_count": sum(1 for row in rows_out if row["status"] == "approved"),
        "isolation_count": sum(1 for row in rows_out if row["isolationCandidate"]),
        "parse_errors": parse_errors,
        "file_count": len(file_info["files"]),
        "orphan_glb_files": orphans,
        "items": rows_out,
    }


def _title_indexes(
    documents: list[dict[str, Any]],
) -> tuple[dict[str, str], tuple[dict[str, str], dict[str, str]]]:
    exact: dict[str, str] = {}
    aliases: dict[str, str] = {}
    for doc in documents:
        exact[mediawiki_key(doc["canonicalTitle"])] = doc["canonicalTitle"]
        for alias in doc["wikiAliases"]:
            aliases.setdefault(mediawiki_key(alias), doc["canonicalTitle"])
    return exact, (aliases, {})


def classify_ns0_pages(
    pages: list[dict[str, Any]], documents: list[dict[str, Any]]
) -> dict[str, Any]:
    exact, (aliases, _) = _title_indexes(documents)
    exact_fold = {key.casefold(): title for key, title in exact.items()}
    alias_fold = {key.casefold(): title for key, title in aliases.items()}
    buckets: dict[str, list[dict[str, Any]]] = {
        "core_matches": [],
        "alias_pages": [],
        "case_variants": [],
        "preserve_redirects": [],
        "preserve_meta": [],
        "delete_candidates": [],
    }
    seen_core: set[str] = set()
    for page in pages:
        title = page.get("title") or ""
        key = mediawiki_key(title)
        record = {
            "title": title,
            "pageid": page.get("pageid"),
            "revid": page.get("revid"),
            "is_redirect": bool(page.get("is_redirect")),
        }
        if key in exact:
            record["canonicalTitle"] = exact[key]
            record["reason"] = f"핵심 {len(documents)} 대표 제목"
            buckets["core_matches"].append(record)
            seen_core.add(exact[key])
            continue
        if key in aliases:
            record["canonicalTitle"] = aliases[key]
            record["reason"] = "대표 문서 별칭. 리다이렉트 유지 여부를 수동 확인"
            buckets["alias_pages"].append(record)
            continue
        folded = key.casefold()
        if folded in exact_fold or folded in alias_fold:
            record["canonicalTitle"] = exact_fold.get(folded) or alias_fold[folded]
            record["reason"] = (
                "대소문자만 다른 기존 제목. 이동 또는 리다이렉트 후 대표 제목으로 맞출 후보"
            )
            buckets["case_variants"].append(record)
            continue
        if record["is_redirect"]:
            record["reason"] = "리다이렉트. 대상 역링크 확인 후 유지"
            buckets["preserve_redirects"].append(record)
            continue
        if key in PRESERVE_EXACT_TITLES or any(hint in title for hint in PRESERVE_HINTS):
            record["reason"] = "대문, 안내, 정책, 목록, 동음이의, 도움말 보존 휴리스틱"
            buckets["preserve_meta"].append(record)
            continue
        record["reason"] = (
            f"핵심 {len(documents)} 대표 제목, 별칭, 대소문자 변형, 보존 휴리스틱에 없음. "
            "사용자 작성 문서일 수 있으므로 수동 승인 전 삭제 후보"
        )
        buckets["delete_candidates"].append(record)
    missing = [doc["canonicalTitle"] for doc in documents if doc["canonicalTitle"] not in seen_core]
    return {
        "page_count": len(pages),
        "core_match_count": len(buckets["core_matches"]),
        "missing_canonical_titles": missing,
        **buckets,
    }


def default_fetch_json(api_url: str, params: dict[str, str]) -> dict[str, Any]:
    if not api_url.startswith(("https://", "http://")):
        raise ValueError("mediawiki api url must be http(s)")
    separator = "&" if "?" in api_url else "?"
    request = Request(
        api_url + separator + urlencode(params),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    with urlopen(request, timeout=30) as response:
        body = response.read()
    parsed = json.loads(body.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("mediawiki response must be an object")
    return parsed


def fetch_ns0_pages(api_url: str, fetch_json: FetchJson | None = None) -> list[dict[str, Any]]:
    """Read NS 0 via list=allpages, then prop=info for lastrevid and the redirect flag."""
    fetch = fetch_json or default_fetch_json
    pages: list[dict[str, Any]] = []
    continuation: dict[str, str] = {}
    while len(pages) < 20000:
        params = {
            "action": "query",
            "format": "json",
            "list": "allpages",
            "apnamespace": "0",
            "aplimit": "max",
            **continuation,
        }
        payload = fetch(api_url, params)
        batch = ((payload.get("query") or {}).get("allpages")) or []
        for item in batch:
            pages.append(
                {
                    "pageid": item.get("pageid"),
                    "title": item.get("title") or "",
                    "ns": item.get("ns", 0),
                }
            )
        token = payload.get("continue") or {}
        if "apcontinue" not in token:
            break
        continuation = {key: value for key, value in token.items() if isinstance(value, str)}
    info: dict[int, dict[str, Any]] = {}
    pageids = [str(page["pageid"]) for page in pages if page.get("pageid") is not None]
    for offset in range(0, len(pageids), 50):
        chunk = pageids[offset : offset + 50]
        payload = fetch(
            api_url,
            {
                "action": "query",
                "format": "json",
                "prop": "info",
                "pageids": "|".join(chunk),
            },
        )
        for raw in ((payload.get("query") or {}).get("pages") or {}).values():
            if isinstance(raw, dict) and raw.get("pageid") is not None:
                info[int(raw["pageid"])] = raw
    enriched = []
    for page in pages:
        meta = info.get(int(page["pageid"])) if page.get("pageid") is not None else None
        enriched.append(
            {
                "title": page["title"],
                "pageid": page.get("pageid"),
                "revid": None if not meta else meta.get("lastrevid"),
                "is_redirect": bool(meta and "redirect" in meta),
            }
        )
    return enriched


def scan_rag(rag_dir: Path, documents: list[dict[str, Any]]) -> dict[str, Any]:
    control = rag_dir / "live" / "control.sqlite"
    index = rag_dir / "index.sqlite"
    report: dict[str, Any] = {
        "directory_present": rag_dir.is_dir(),
        "control_present": control.is_file(),
        "index_present": index.is_file(),
        "visibility_rows": 0,
        "distinct_titles": 0,
        "exact_matches": [],
        "casefold_matches": [],
        "missing_canonical_titles": [],
        "evidence_rows": None,
        "catalog_rows": None,
    }
    if not control.is_file():
        report["missing_canonical_titles"] = [doc["canonicalTitle"] for doc in documents]
        return report
    titles: list[str] = []
    with connect_readonly(control) as connection:
        if "visibility" not in _table_names(connection):
            report["missing_canonical_titles"] = [doc["canonicalTitle"] for doc in documents]
            return report
        titles = [row[0] for row in connection.execute("SELECT title FROM visibility") if row[0]]
    report["visibility_rows"] = len(titles)
    report["distinct_titles"] = len(set(titles))
    by_key = {mediawiki_key(title): title for title in titles}
    by_fold: dict[str, str] = {}
    for title in titles:
        by_fold.setdefault(mediawiki_key(title).casefold(), title)
    exact_hits = []
    folded_hits = []
    missing = []
    for doc in documents:
        key = mediawiki_key(doc["canonicalTitle"])
        if key in by_key:
            exact_hits.append({"canonicalTitle": doc["canonicalTitle"], "ragTitle": by_key[key]})
        elif key.casefold() in by_fold:
            folded_hits.append(
                {
                    "canonicalTitle": doc["canonicalTitle"],
                    "ragTitle": by_fold[key.casefold()],
                }
            )
        else:
            missing.append(doc["canonicalTitle"])
    report["exact_matches"] = exact_hits
    report["casefold_matches"] = folded_hits
    report["missing_canonical_titles"] = missing
    if index.is_file():
        with connect_readonly(index) as connection:
            names = _table_names(connection)
            if "evidence" in names:
                report["evidence_rows"] = connection.execute(
                    "SELECT COUNT(*) FROM evidence"
                ).fetchone()[0]
            if "catalog" in names:
                report["catalog_rows"] = connection.execute(
                    "SELECT COUNT(*) FROM catalog"
                ).fetchone()[0]
    return report


def scan_sqlite_overview(
    connection: sqlite3.Connection | None, seed: dict[str, Any]
) -> dict[str, Any]:
    if connection is None:
        return {"present": False, "tables": []}
    tables = []
    names = _table_names(connection)
    for name in sorted(names):
        if name.startswith("sqlite_"):
            continue
        ident = _safe_ident(name)
        count = connection.execute(f'SELECT COUNT(*) FROM "{ident}"').fetchone()[0]
        tables.append({"name": name, "rows": count})
    catalog_note: dict[str, Any] | None = None
    if "studio_catalog" in names:
        rows = connection.execute("SELECT kind, id FROM studio_catalog").fetchall()
        ids = [row[1] for row in rows]
        seed_ids = {part["id"] for part in seed.get("parts") or []} | {
            case["id"] for case in seed.get("cases") or []
        }
        catalog_note = {
            "rows": len(rows),
            "retired_ids_present": [part_id for part_id in RETIRED_PART_IDS if part_id in ids],
            "seed_ids_absent": sorted(seed_ids - set(ids)),
        }
    return {"present": True, "tables": tables, "studio_catalog": catalog_note}


def run_audit(
    *,
    seed_path: Path = DEFAULT_SEED,
    catalog_path: Path = DEFAULT_CATALOG,
    db_path: Path = DEFAULT_DB,
    submissions_dir: Path = DEFAULT_SUBMISSIONS,
    rag_dir: Path | None = DEFAULT_RAG,
    mediawiki_api: str | None = None,
    fetch_json: FetchJson | None = None,
) -> dict[str, Any]:
    seed = load_seed(seed_path)
    catalog_text = catalog_path.read_text(encoding="utf-8")
    catalog, catalog_meta = parse_hardware_catalog(catalog_text, seed.get("parts") or [])
    documents = canonical_documents(seed)
    sku_count = sum(doc["skuCount"] for doc in documents)
    generic = [
        {
            "id": part["id"],
            "category": part.get("category"),
            "glbUrl": part.get("glbUrl"),
            "wikiTitle": part.get("wikiTitle"),
            "isGeneric": bool(part.get("isGeneric")),
        }
        for part in seed.get("parts") or []
        if _is_generic(part)
    ]
    connection = None
    db_error = None
    if db_path.is_file():
        connection = connect_readonly(db_path)
    else:
        db_error = "database file is absent"
    try:
        builds = scan_saved_builds(connection)
        submissions = scan_submissions(connection, submissions_dir, documents)
        overview = scan_sqlite_overview(connection, seed)
    finally:
        if connection is not None:
            connection.close()
    mediawiki: dict[str, Any]
    if not mediawiki_api:
        mediawiki = {"queried": False}
    else:
        try:
            pages = fetch_ns0_pages(mediawiki_api, fetch_json)
            mediawiki = {
                "queried": True,
                "api": mediawiki_api,
                **classify_ns0_pages(pages, documents),
            }
        except (
            HTTPError,
            URLError,
            TimeoutError,
            ValueError,
            json.JSONDecodeError,
            OSError,
        ) as exc:
            mediawiki = {"queried": True, "api": mediawiki_api, "error": str(exc)}
    rag: dict[str, Any] | None
    if rag_dir is None:
        rag = None
    else:
        try:
            rag = scan_rag(rag_dir, documents)
        except (sqlite3.Error, OSError, ValueError) as exc:
            rag = {"directory_present": rag_dir.is_dir(), "error": str(exc)}
    return {
        "read_only": True,
        "seed": str(seed_path),
        "catalog": str(catalog_path),
        "database": {
            "path": str(db_path),
            "present": db_path.is_file(),
            "error": db_error,
            **overview,
        },
        "canonical": {
            "document_count": len(documents),
            "sku_count": sku_count,
            "case_count": len(seed["cases"]),
            "documents": documents,
        },
        "generic_glb": generic,
        "adapters": [
            {"glbUrl": item.get("glbUrl"), "mountInterface": item.get("mountInterface")}
            for item in seed.get("adapters") or []
        ],
        "retired_part_ids": list(RETIRED_PART_IDS),
        "catalog_diff": compare_catalogs(seed, catalog, catalog_meta),
        "saved_builds": builds,
        "submissions": submissions,
        "rag": rag,
        "mediawiki": mediawiki,
    }


def summary_counts(report: dict[str, Any]) -> dict[str, Any]:
    builds = report["saved_builds"]
    submissions = report["submissions"]
    diff = report["catalog_diff"]
    rag = report.get("rag") or {}
    wiki = report["mediawiki"]
    return {
        "canonical_documents": report["canonical"]["document_count"],
        "commercial_skus": report["canonical"]["sku_count"],
        "generic_glb": len(report["generic_glb"]),
        "retired_part_ids": len(report["retired_part_ids"]),
        "saved_builds_total": builds["total_builds"],
        "saved_builds_affected": builds["affected_builds"],
        "saved_builds_table_present": builds["table_present"],
        "submissions_pending": submissions["pending_count"],
        "submissions_approved": submissions["approved_count"],
        "submissions_isolation_candidates": submissions["isolation_count"],
        "submissions_table_present": submissions["table_present"],
        "submissions_directory_present": submissions["directory_present"],
        "seed_fallback_mismatch_count": diff["mismatch_count"],
        "catalog_mode": diff["mode"],
        "ids_only_in_catalog": len(diff["ids_only_in_catalog"]),
        "ids_only_in_seed": len(diff["ids_only_in_seed"]),
        "wiki_title_missing_in_catalog": len(diff["wiki_title_missing_in_catalog"]),
        "wiki_title_conflicts": len(diff["wiki_title_mismatch"]),
        "rag_exact_canonical_matches": None
        if report.get("rag") is None
        else len(rag.get("exact_matches") or []),
        "rag_casefold_canonical_matches": None
        if report.get("rag") is None
        else len(rag.get("casefold_matches") or []),
        "rag_visibility_rows": None if report.get("rag") is None else rag.get("visibility_rows"),
        "mediawiki_queried": wiki.get("queried"),
        "mediawiki_core_matches": wiki.get("core_match_count"),
        "mediawiki_delete_candidates": None
        if "delete_candidates" not in wiki
        else len(wiki["delete_candidates"]),
        "mediawiki_error": wiki.get("error"),
    }


def render_markdown(report: dict[str, Any]) -> str:
    counts = summary_counts(report)
    lines = [
        "# SFFWiki 공개 전환 인벤토리 (읽기 전용)",
        "",
        "운영 데이터는 변경하지 않았다. 삭제 후보는 수동 승인 전 목록이다.",
        "",
        "## 요약",
        "",
        f"- 대표 위키 문서 {counts['canonical_documents']}종, 상용 GLB SKU {counts['commercial_skus']}종, 범용 GLB {counts['generic_glb']}종",
        f"- 저장 빌드 {counts['saved_builds_total']}건 중 삭제 예정 부품 참조 {counts['saved_builds_affected']}건 (테이블 존재: {counts['saved_builds_table_present']})",
        f"- 제출물 대기 {counts['submissions_pending']}건, 승인 {counts['submissions_approved']}건, 격리 후보 {counts['submissions_isolation_candidates']}건",
        f"- 시드/폴백 불일치 {counts['seed_fallback_mismatch_count']}건 (모드 `{counts['catalog_mode']}`)",
        "",
        f"## 저장 빌드 — 삭제 예정 {len(RETIRED_PART_IDS)}종",
        "",
        "| partId | builds | build ids |",
        "|---|---:|---|",
    ]
    for part_id, bucket in report["saved_builds"]["by_id"].items():
        ids = ", ".join(bucket["buildIds"]) or "—"
        lines.append(f"| `{part_id}` | {bucket['buildCount']} | {ids} |")
    lines.extend(["", "## 커뮤니티 제출물", ""])
    if not report["submissions"]["items"]:
        lines.append("승인/대기 제출물 행이 없다.")
    else:
        lines.extend(
            [
                "| status | id | partId | wikiTitle | isolation | R2/GLB |",
                "|---|---|---|---|---|---|",
            ]
        )
        for item in report["submissions"]["items"]:
            link = item["publishedGlbUrl"] or (", ".join(item["localFiles"]) or "—")
            lines.append(
                f"| {item['status']} | `{item['id']}` | `{item['partId'] or '—'}` | {item['wikiTitle'] or '—'} | {item['isolationCandidate']} | {link} |"
            )
    if report["submissions"]["orphan_glb_files"]:
        lines.append("")
        lines.append(
            "DB 행과 연결되지 않은 GLB: "
            + ", ".join(f"`{name}`" for name in report["submissions"]["orphan_glb_files"])
        )
    diff = report["catalog_diff"]
    lines.extend(
        [
            "",
            "## 시드 / hardwareCatalog.ts",
            "",
            f"- 모드: `{diff['mode']}`",
            f"- 시드에만 있는 부품 ID: {', '.join(f'`{item}`' for item in diff['ids_only_in_seed']) or '없음'}",
            f"- 폴백에만 있는 부품 ID: {', '.join(f'`{item}`' for item in diff['ids_only_in_catalog']) or '없음'}",
            f"- 폴백 wikiTitle 누락: {len(diff['wiki_title_missing_in_catalog'])}건",
            f"- 폴백 wikiTitle 값 불일치: {len(diff['wiki_title_mismatch'])}건",
            f"- 부품 폴백 밖의 케이스 ID: {', '.join(f'`{item}`' for item in diff['cases_outside_part_fallback']) or '없음'}",
            "",
        ]
    )
    wiki = report["mediawiki"]
    lines.append("## MediaWiki NS 0")
    lines.append("")
    if not wiki.get("queried"):
        lines.append("API를 지정하지 않아 오프라인 조사만 수행했다.")
    elif wiki.get("error"):
        lines.append(f"조회 오류: {wiki['error']}")
    else:
        lines.append(
            f"문서 {wiki['page_count']}건, 핵심 제목 일치 {wiki['core_match_count']}건, "
            f"삭제 후보 {len(wiki['delete_candidates'])}건, 누락 대표 제목 {len(wiki['missing_canonical_titles'])}건."
        )
        if wiki["missing_canonical_titles"]:
            lines.append("")
            lines.append("누락 대표 제목: " + ", ".join(wiki["missing_canonical_titles"]))
    rag = report.get("rag")
    lines.extend(["", "## 로컬 RAG", ""])
    if rag is None:
        lines.append("RAG 디렉터리를 건너뛰었다.")
    elif rag.get("error"):
        lines.append(f"읽기 오류: {rag['error']}")
    elif not rag.get("directory_present"):
        lines.append("`outputs/rag` 디렉터리가 없다.")
    else:
        lines.append(
            f"visibility {rag.get('visibility_rows')}행, 제목 {rag.get('distinct_titles')}개, "
            f"대표 제목 정확 일치 {len(rag.get('exact_matches') or [])}건, "
            f"대소문자만 다른 일치 {len(rag.get('casefold_matches') or [])}건."
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only SFFWiki launch inventory audit")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--submissions-dir", type=Path, default=DEFAULT_SUBMISSIONS)
    parser.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--rag-dir", type=Path, default=DEFAULT_RAG)
    parser.add_argument("--no-rag", action="store_true")
    parser.add_argument("--mediawiki-api", default=None, help="Read-only MediaWiki api.php URL")
    parser.add_argument("--output-json", type=Path, default=None)
    parser.add_argument("--output-md", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        report = run_audit(
            seed_path=args.seed,
            catalog_path=args.catalog,
            db_path=args.db,
            submissions_dir=args.submissions_dir,
            rag_dir=None if args.no_rag else args.rag_dir,
            mediawiki_api=args.mediawiki_api,
        )
    except (OSError, ValueError, json.JSONDecodeError, sqlite3.Error) as exc:
        print(f"audit failed: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(summary_counts(report), ensure_ascii=False, indent=2)
    print(text)
    if args.output_json:
        args.output_json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.output_md:
        args.output_md.write_text(render_markdown(report), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
