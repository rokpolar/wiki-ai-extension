"""Site-independent specification evidence. Extraction never confirms product facts."""

from __future__ import annotations

import json
import re
from functools import lru_cache

from bs4 import BeautifulSoup

from app.sources.readable import _limited_text

MAX_ROWS = 200
MAX_TABLES = 40

_ALIASES = {
    "fan": {
        "size": ["Frame Size", "Fan Size"],
        "bearing": ["Bearing Type"],
        "speed_modes": ["Speed", "Max. Speed", "Fan Speed"],
        "max_airflow": ["Max. Airflow", "Air Flow"],
        "max_pressure": ["Max. Static Pressure", "Max. Air Pressure", "Static Pressure"],
        "max_noise": ["Max. Noise Level", "Max. Sound Level", "Noise Level"],
        "connector": ["PWM Connector"],
    },
}
_UNITS = re.compile(
    r"(?<![A-Za-z])(?:mm\s*H\s*[₂2]\s*O|(?:Inch|in)\s*H\s*[₂2]\s*O|"
    r"[mM][³3]/[hH]|dB\(A\)|dBA|RPM|CFM|MT/s|Gbps|Mbps|MHz|GHz|mAh|Wh|"
    r"mm|cm|kg|mg|GB|TB|MB|°C|℃|W|V|A|L|g)(?![A-Za-z])"
)


@lru_cache(maxsize=1)
def _field_index():
    from app.products.schema import CATEGORIES

    index = {}
    for category, definition in CATEGORIES.items():
        for section in ("fields", "configurations"):
            for name, spec in definition.get(section, {}).items():
                names = [name, spec.get("param") or "", *_ALIASES.get(category, {}).get(name, [])]
                for label in names:
                    key = re.sub(r"[^a-z0-9가-힣]", "", label.casefold())
                    if key:
                        index.setdefault(key, []).append(
                            {"category": category, "path": section + "." + name}
                        )
    return index


def _field_suggestions(label):
    return _field_index().get(re.sub(r"[^a-z0-9가-힣]", "", label.casefold()), [])


def candidate_metadata(label, value):
    """Keep a literal unit token; this is evidence, never a converted fact."""
    units = _UNITS.findall(value)
    return {"field_suggestions": _field_suggestions(label), "raw_units": list(dict.fromkeys(units))}


def _text(node):
    return _limited_text(node, 2048, own_table=node.find_parent("table"))[0]


def _grid(table):
    """Expand spans while retaining the original cell location and header role."""
    grid, spans, count = [], {}, 0
    for ri, row in enumerate(table.find_all("tr")[:MAX_ROWS]):
        if row.find_parent("table") is not table:
            continue
        cells, ci = [], 0
        for cell in row.find_all(["td", "th"], recursive=False):
            while (ri, ci) in spans:
                cells.append(spans.pop((ri, ci)))
                ci += 1
            item = {"text": _text(cell), "header": cell.name == "th", "row": ri, "column": ci}
            try:
                rs = max(1, min(int(cell.get("rowspan", 1)), MAX_ROWS))
                cs = max(1, min(int(cell.get("colspan", 1)), 32))
            except (TypeError, ValueError):
                rs, cs = 1, 1
            for offset in range(cs):
                cells.append(item)
                for dr in range(1, rs):
                    spans[(ri + dr, ci + offset)] = item
            ci += cs
            if ci >= 64:
                break
        while (ri, ci) in spans:
            cells.append(spans.pop((ri, ci)))
            ci += 1
        if cells:
            grid.append(cells)
            count += len(cells)
            if count >= 800:
                break
    return grid


def _title(node):
    caption = node.find("caption") if node.name == "table" else None
    heading = caption or node.find_previous(["h1", "h2", "h3", "h4"])
    return _text(heading) if heading else ""


def _block_rows(parent):
    """Read repeated label/value columns, including a unit widget in the label cell."""
    cells = [c for c in parent.find_all(recursive=False)[: MAX_ROWS * 5] if _text(c)]
    if len(cells) < 2:
        return None
    headings = [c if c.name in {"h3", "h4", "h5"} else c.find(["h3", "h4", "h5"]) for c in cells]
    if not any(headings) or any(len(c.find_all(["h3", "h4", "h5"])) > 1 for c in cells):
        return None
    rows, units, headers = [], [], []
    i = 0
    while i < len(cells) and headings[i] and _text(cells[i]) == _text(headings[i]):
        headers.append(_text(headings[i]))
        i += 1
    # Multiple consecutive headings describe columns; a single heading starts a key/value row.
    if len(headers) > 1:
        rows.append(["", *headers])
        units.append("")
    else:
        i = 0
    while i < len(cells):
        if not headings[i]:
            return None
        label = _text(headings[i])
        literal = _limited_text(cells[i], 2048, separator="")[0]
        unit = literal[len(label) :].strip() if literal.startswith(label) else ""
        # Extra non-unit text in the label cell is ambiguous, not a unit.
        if unit and not _UNITS.fullmatch(unit):
            return None
        i += 1
        values = []
        while i < len(cells) and not headings[i]:
            values.append(_text(cells[i]))
            i += 1
        if (
            not values
            or (len(values) == 1 and _UNITS.fullmatch(values[0]))
            or (len(headers) > 1 and len(values) != len(headers))
        ):
            return None
        rows.append([label, *values])
        units.append(unit)
    return (rows, units, len(headers) > 1) if rows else None


def extract_specifications(html: str, url: str, *, soup: BeautifulSoup | None = None) -> dict:
    """Read specification tables and blocks. A caller that already parsed html can pass the
    unmodified soup; it is only read.
    """
    if soup is None:
        soup = BeautifulSoup(html, "html.parser")
    tables, candidates, warnings = [], [], []
    truncated = False

    def add(rows, title, kind, grid=None, properties=None, units=None, column_headers=False):
        nonlocal truncated
        if len(tables) >= MAX_TABLES:
            truncated = True
            return
        tid = f"table-{len(tables) + 1}"
        tables.append(
            {"table_id": tid, "title": title, "kind": kind, "rows": rows, "cells": grid or []}
        )
        headers = []
        for ri, row in enumerate(rows):
            if column_headers and ri == 0:
                headers = row
                continue
            if len(row) < 2 or not row[0]:
                continue
            if grid and all(cell["header"] for cell in grid[ri]):
                headers = [
                    (headers[i] + " / " if i < len(headers) and headers[i] != cell else "") + cell
                    for i, cell in enumerate(row)
                ]
                continue
            # Each comparison column stays separate. Never choose a model column implicitly.
            for ci, value in enumerate(row[1:], 1):
                if not value:
                    continue
                unit = units[ri] if units else ""
                column = headers[ci] if ci < len(headers) else None
                mode = bool(column and re.search(r"profile|mode|모드", title, re.I))
                candidates.append(
                    {
                        "raw_label": row[0],
                        "raw_value": value,
                        "table_title": title,
                        **(
                            {"raw_property": properties[ri]}
                            if properties and ri < len(properties)
                            else {}
                        ),
                        **candidate_metadata(row[0], value + (" " + unit if unit else "")),
                        "raw_unit_cell": unit or None,
                        "model_column": column,
                        "scope": {
                            "kind": "mode" if mode else "model_or_configuration",
                            "name": column,
                        }
                        if column
                        else None,
                        "requires_review": len(row) > 2,
                        "locator": {"url": url, "table_id": tid, "row": ri, "column": ci},
                        "method": kind,
                    }
                )

    raw_tables = soup.find_all("table", limit=MAX_TABLES + 1)
    truncated = len(raw_tables) > MAX_TABLES
    for table in raw_tables[:MAX_TABLES]:
        grid = _grid(table)
        if (
            len(table.find_all("tr", limit=MAX_ROWS + 1)) > MAX_ROWS
            or sum(len(row) for row in grid) >= 800
            or any(len(row) >= 64 for row in grid)
        ):
            truncated = True
        add([[cell["text"] for cell in row] for row in grid], _title(table), "html_table", grid)
    for dl in soup.find_all("dl", limit=MAX_TABLES):
        rows = []
        for dt in dl.find_all("dt", recursive=False)[:MAX_ROWS]:
            dd = dt.find_next_sibling()
            if dd and dd.name == "dd":
                rows.append([_text(dt), _text(dd)])
        if rows:
            add(rows, _title(dl), "definition_list")
    block_parents = {}
    for marker in soup.select('[class*="spec"], [class*="attribute"], [role="table"]')[:400]:
        # A nested label widget may be several wrappers below the repeated columns.
        for parent in [marker, *list(marker.parents)[:4]]:
            if parent.name in {"div", "section", "article"}:
                block_parents[id(parent)] = parent
    recognized = []
    for parent in block_parents.values():
        if parent.name in {"table", "dl"} or parent.find(["table", "dl"]):
            continue
        blocks = _block_rows(parent)
        if blocks:
            recognized.append(parent)
            rows, units, headers = blocks
            add(rows, _title(parent), "key_value_blocks", units=units, column_headers=headers)
    recognized_ids = {id(p) for p in recognized}
    for parent in block_parents.values():
        if id(parent) in recognized_ids or any(id(p) in recognized_ids for p in parent.parents):
            continue
        if parent.name in {"table", "dl"} or parent.find(["table", "dl"]):
            continue
        rows = []
        for row in parent.find_all(recursive=False)[:MAX_ROWS]:
            cells = row.find_all(recursive=False)
            if (
                len(cells) == 2
                and all(_text(c) for c in cells)
                and not _UNITS.fullmatch(_text(cells[1]))
            ):
                rows.append([_text(c) for c in cells])
        if rows:
            add(rows, _title(parent), "key_value_blocks")

    def product_properties(data, depth=0):
        if depth > 16:
            return
        if isinstance(data, list):
            for item in data[:100]:
                product_properties(item, depth + 1)
        elif isinstance(data, dict):
            types = data.get("@type", [])
            if types == "Product" or isinstance(types, list) and "Product" in types:
                props = data.get("additionalProperty", [])
                props = props if isinstance(props, list) else [props]
                rows = [
                    [
                        str(p.get("name", ""))[:2048],
                        (
                            str(p.get("value", ""))
                            + (" " + str(p["unitText"]) if p.get("unitText") else "")
                        )[:2048],
                    ]
                    for p in props[:MAX_ROWS]
                    if isinstance(p, dict)
                ]
                rows += [
                    [key, str(data[key])[:2048]]
                    for key in ("width", "height", "depth", "weight", "material", "color")
                    if key in data
                ]
                if rows:
                    add(
                        rows,
                        str(data.get("name", ""))[:1024],
                        "json_ld",
                        properties=[p for p in props[:MAX_ROWS] if isinstance(p, dict)],
                    )
            product_properties(data.get("@graph", []), depth + 1)

    for script in soup.find_all("script", type="application/ld+json", limit=20):
        text = script.string or ""
        if len(text) <= 65536:
            try:
                product_properties(json.loads(text))
            except (ValueError, RecursionError):
                warnings.append("invalid_json_ld")
    for product in soup.select('[itemscope][itemtype$="/Product"]')[:20]:
        rows = []
        for prop in product.select('[itemprop="additionalProperty"]')[:MAX_ROWS]:
            if (
                next(
                    (
                        p
                        for p in prop.parents
                        if p.has_attr("itemscope")
                        and str(p.get("itemtype", "")).endswith("/Product")
                    ),
                    None,
                )
                is not product
            ):
                continue
            name, value = (
                prop.select_one('[itemprop="name"]'),
                prop.select_one('[itemprop="value"]'),
            )
            if name and value:
                unit = prop.select_one('[itemprop="unitText"]')
                rows.append(
                    [
                        name.get("content") or _text(name),
                        (value.get("content") or _text(value))
                        + (" " + (unit.get("content") or _text(unit)) if unit else ""),
                    ]
                )
        for key in ("width", "height", "depth", "weight", "material", "color"):
            value = product.select_one(f'[itemprop="{key}"]')
            if (
                value
                and next(
                    (
                        p
                        for p in value.parents
                        if p.has_attr("itemscope")
                        and str(p.get("itemtype", "")).endswith("/Product")
                    ),
                    None,
                )
                is product
            ):
                rows.append([key, value.get("content") or _text(value)])
        if rows:
            name = next(
                (
                    node
                    for node in product.select('[itemprop="name"]')
                    if node.find_parent(attrs={"itemscope": True}) is product
                ),
                None,
            )
            add(rows, (name.get("content") or _text(name)) if name else "", "microdata")
    # Repeated labels with different values may describe different configurations
    # even when each table has only two columns. Do not combine their other rows.
    labels = {}
    for candidate in candidates:
        key = re.sub(r"\s+", "", candidate["raw_label"].casefold())
        labels.setdefault(key, []).append(candidate)
    ambiguous = {
        c["locator"]["table_id"]
        for group in labels.values()
        if len({c["raw_value"] for c in group}) > 1
        and len({(c["locator"]["table_id"], c["locator"]["row"]) for c in group}) > 1
        for c in group
    }
    ambiguous.update(
        t["table_id"]
        for t in tables
        if re.search(
            r"configur|variant|revision|\bwith(?:out)?\b|버전|구성|리비전|장착", t["title"], re.I
        )
    )
    product_tables = [t for t in tables if t["kind"] in {"json_ld", "microdata"}]
    if len({t["title"] for t in product_tables if t["title"]}) > 1:
        ambiguous.update(t["table_id"] for t in product_tables)
    for candidate in candidates:
        if candidate["locator"]["table_id"] in ambiguous:
            candidate.update(requires_review=True, scope_conflict=True)
    if ambiguous:
        warnings.append("table_model_or_configuration_scope_requires_review")
    truncated = truncated or len(candidates) > 2000
    if truncated:
        warnings.append("specification_limits_reached")
    if not candidates:
        warnings.append("no_structured_specs")
    return {
        "spec_tables": tables,
        "spec_candidates": candidates[:2000],
        "warnings": warnings,
        "claim_verification": "unverified",
        "truncated": truncated,
        "structured_extraction_status": "candidates_found" if candidates else "empty",
        "next_actions": []
        if candidates
        else ["inspect the source text and supply verifiable evidence for facts absent from HTML"],
    }
