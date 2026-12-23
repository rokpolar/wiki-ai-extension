"""Bounded public-page extraction. Fetch success is distinct from verification."""

import json
import re
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import CData, Comment, Declaration, Doctype, ProcessingInstruction

from app.core.timeutil import utc_iso

OUTPUT_MAX_BYTES = 256 * 1024
TABLE_MAX_BYTES = 96 * 1024
DOWNLOAD_MAX_BYTES = 32 * 1024
URL_MAX_CHARS = 4096


def source_url(value):
    text = (value or "").strip()
    link = re.fullmatch(r"\[[^\]]*\]\((https?://\S+)\)", text)
    if link:
        text = link[1]
    try:
        parts = urlsplit(text)
        if (
            len(text) > URL_MAX_CHARS
            or parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            raise ValueError()
    except ValueError as exc:
        raise ValueError("공인 HTTP(S) 순수 URL 또는 전체 Markdown 링크가 필요합니다.") from exc
    return text


def serialized_size(value):
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _limited_text(node, cap, separator=" ", *, exclude_tables=False, own_table=None):
    """Stop consuming DOM strings at the cap; do not build unrestricted get_text()."""
    parts, used, truncated = [], 0, False
    for piece in node.descendants:
        if (
            not isinstance(piece, NavigableString)
            or isinstance(piece, (Comment, Declaration, Doctype, ProcessingInstruction, CData))
            or piece.find_parent(["script", "style", "noscript", "template", "svg"])
        ):
            continue
        parent_table = piece.find_parent("table")
        if exclude_tables and parent_table is not None:
            continue
        if own_table is not None and parent_table is not own_table:
            continue
        value = piece.strip()
        if not value:
            continue
        room = cap - used - (len(separator) if parts else 0)
        if room <= 0:
            truncated = True
            break
        clipped = value[:room]
        parts.append(clipped)
        used += len(clipped) + (len(separator) if len(parts) > 1 else 0)
        if len(clipped) != len(value):
            truncated = True
            break
    return separator.join(parts), truncated


def bound_result(result, max_bytes=OUTPUT_MAX_BYTES):
    """Apply the cap after the complete source-tool envelope has been assembled.

    URLs/status/read provenance survive trimming. Locators identify discarded
    optional extraction output; callers can follow the original URL for more.
    """
    cuts = result.setdefault("truncations", [])

    # Strings in metadata/error/JSON-LD fields must not defeat the output cap.
    def clip(value, path=""):
        if isinstance(value, str):
            key = path.rsplit(".", 1)[-1]
            cap = (
                60000
                if key in {"text", "body_text"}
                else 4000
                if key in {"clean_text", "raw_text"}
                else 4096
            )
            if len(value) > cap:
                if len(cuts) < 100:
                    cuts.append(path[:512])
                return value[:cap]
            return value
        if isinstance(value, dict):
            return {str(k)[:1024]: clip(v, f"{path}.{k}".strip(".")) for k, v in value.items()}
        if isinstance(value, list):
            return [clip(v, f"{path}[{i}]") for i, v in enumerate(list(value))]
        return value

    result = clip(result)
    cuts = result["truncations"]
    while serialized_size(result) > max_bytes:
        locator = None
        if result.get("spec_candidates"):
            result["spec_candidates"] = result["spec_candidates"][
                : len(result["spec_candidates"]) // 2
            ]
            locator = "spec_candidates:output_budget"
        elif result.get("spec_tables"):
            result["spec_tables"] = result["spec_tables"][: len(result["spec_tables"]) // 2]
            locator = "spec_tables:output_budget"
        elif result.get("extra_specs"):
            key = next(reversed(result["extra_specs"]))
            del result["extra_specs"][key]
            locator = "extra_specs:output_budget"
        elif result.get("tables"):
            table_index = len(result["tables"]) - 1
            rows = result["tables"][-1].get("rows", [])
            if rows:
                rows.pop()
                locator = f"tables[{table_index}].rows[{len(rows)}:]:output_budget"
            else:
                result["tables"].pop()
                locator = f"tables[{table_index}:]:output_budget"
            result["tables_truncated"] = True
        elif result.get("downloads"):
            result["downloads"].pop()
            result["downloads_truncated"] = True
            locator = "downloads:output_budget"
        else:
            for key in (
                "raw_text",
                "clean_text",
                "text",
                "body_text",
                "warnings",
                "link_errors",
                "images",
                "specs",
            ):
                value = result.get(key)
                if value:
                    result[key] = value[: len(value) // 2] if isinstance(value, (str, list)) else {}
                    locator = key + ":output_budget"
                    break
            if locator is None:
                # Only bounded scalar metadata should remain; protect future envelopes too.
                protected = {
                    "success",
                    "source_url",
                    "requested_url",
                    "final_url",
                    "canonical_url",
                    "status",
                    "checked_at",
                    "read_method",
                    "claim_verification",
                    "error_type",
                    "retryable",
                }
                removable = next(
                    (
                        key
                        for key in reversed(result)
                        if key not in protected and key != "truncations"
                    ),
                    None,
                )
                if removable is None:
                    break
                del result[removable]
                locator = removable + ":output_budget"
        if locator not in cuts and len(cuts) < 100:
            cuts.append(locator)
        result["truncated"] = True
    return result


def extract_readable(html, url, max_chars=30000):
    soup = BeautifulSoup(html, "html.parser")
    errors, downloads, cuts = [], [], []

    def resolve(href):
        try:
            return source_url(urljoin(url, href)) if href else None
        except ValueError:
            if len(errors) < 20:
                errors.append({"code": "invalid_link", "href": str(href)[:500]})
            return None

    canonical = soup.find("link", rel="canonical")
    canonical_url = resolve(canonical.get("href", "")) if canonical else None
    title = _limited_text(soup.title, 1000)[0] if soup.title else ""
    cap = max(1000, min(int(max_chars), 60000))

    from app.sources.community import extract_dcinside_post, extract_post_images
    from app.sources.specifications import extract_specifications

    # These only read the tree, so they share it before page chrome is removed below.
    evidence = extract_specifications(html, url, soup=soup)
    dc_post = extract_dcinside_post(html, url, max_chars=cap, soup=soup)
    if dc_post is not None:
        title = dc_post["post_title"] or title
        post_meta = {
            "site": dc_post["site"],
            "post_title": dc_post["post_title"],
            "author": dc_post["author"],
            "published_at": dc_post["published_at"],
            "gallery": dc_post["gallery"],
            "gallery_id": dc_post["gallery_id"],
        }
        post_images = [
            {"image_url": item["image_url"], "alt": item["alt"]} for item in dc_post["images"]
        ]
        image_count = dc_post["image_count"]
    else:
        post_meta = None
        extracted_imgs = extract_post_images(html, url, soup=soup)
        post_images = [
            {"image_url": item["image_url"], "alt": item["alt"]} for item in extracted_imgs
        ]
        image_count = len(post_images)

    download_cut, download_bytes = False, 0
    seen_downloads = set()
    for link in soup.descendants:
        if not isinstance(link, Tag) or link.name != "a" or not link.get("href"):
            continue
        href = resolve(link["href"])
        label, _ = _limited_text(link, 200)
        if href and (
            re.search(
                r"\.pdf(?:[?#]|$)|manual|download|매뉴얼|설명서|다운로드", href + " " + label, re.I
            )
            or link.has_attr("download")
        ):
            item = {
                "label": label,
                "url": href,
                "kind": "manual"
                if re.search(r"manual|매뉴얼|설명서|\.pdf", href + " " + label, re.I)
                else "download",
            }
            if href in seen_downloads:
                continue
            cost = serialized_size(item) + 2
            if len(downloads) >= 50 or download_bytes + cost > DOWNLOAD_MAX_BYTES:
                download_cut = True
                cuts.append(f"downloads[{len(downloads)}:]")
                break
            downloads.append(item)
            seen_downloads.add(href)
            download_bytes += cost
    for node in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
        node.decompose()
    for node in soup.select('[role="navigation"], [role="banner"], [role="contentinfo"]'):
        node.decompose()
    if dc_post is not None:
        root = soup.select_one(".write_div") or soup.select_one(".thum-txtin") or soup
        text, text_cut = dc_post["text"], dc_post["truncated"]
    else:
        root = soup.find("main") or soup.find("article") or soup.body or soup
        # Table content has one representation: tables, rather than duplicated body text.
        text, text_cut = _limited_text(root, cap, "\n", exclude_tables=True)
    if text_cut:
        cuts.append(f"text[{len(text)}:]")
    tables, tables_cut, table_bytes, exhausted = [], False, 0, False
    table_nodes = (
        node for node in root.descendants if isinstance(node, Tag) and node.name == "table"
    )
    for ti, table in enumerate(table_nodes):
        if ti >= 20:
            tables_cut = True
            cuts.append("tables[20:]")
            break
        rows = []
        row_nodes = (
            node
            for node in table.descendants
            if isinstance(node, Tag) and node.name == "tr" and node.find_parent("table") is table
        )
        for ri, row in enumerate(row_nodes):
            if ri >= 100:
                tables_cut = True
                cuts.append(f"tables[{ti}].rows[100:]")
                break
            cells = []
            cell_nodes = (
                node for node in row.children if isinstance(node, Tag) and node.name in {"th", "td"}
            )
            for ci, cell in enumerate(cell_nodes):
                if ci >= 30:
                    tables_cut = True
                    cuts.append(f"tables[{ti}].rows[{ri}].cells[30:]")
                    break
                value, cut = _limited_text(cell, 1024, own_table=table)
                cost = serialized_size(value) + 2
                if table_bytes + cost + 32 > TABLE_MAX_BYTES:
                    tables_cut, exhausted = True, True
                    cuts.append(f"tables[{ti}].rows[{ri}].cells[{ci}:]:output_budget")
                    break
                cells.append(value)
                table_bytes += cost
                if cut:
                    tables_cut = True
                    if len(cuts) < 100:
                        cuts.append(f"tables[{ti}].rows[{ri}].cells[{ci}][{len(value)}:]")
            if cells:
                rows.append(cells)
                table_bytes += 4
            if exhausted:
                break
        tables.append({"rows": rows})
        table_bytes += 16
        if exhausted:
            break
    return bound_result(
        {
            **evidence,
            "title": title,
            "text": text,
            "truncated": text_cut or evidence.get("truncated", False),
            "tables": tables,
            "tables_truncated": tables_cut,
            "downloads": downloads,
            "downloads_truncated": download_cut,
            "images": post_images,
            "image_count": image_count,
            **({"post": post_meta} if post_meta else {}),
            "canonical_url": canonical_url,
            "link_errors": errors,
            "truncations": cuts[:100],
            "source_url": str(url)[:URL_MAX_CHARS],
            "limits": {
                "output_bytes": OUTPUT_MAX_BYTES,
                "tables": 20,
                "rows": 100,
                "cells": 30,
                "cell_chars": 1024,
            },
        }
    )


def fetch_metadata(requested, result):
    return {
        "requested_url": requested[:URL_MAX_CHARS],
        "final_url": ((result.url or requested) if result else "")[:URL_MAX_CHARS] or None,
        "status": result.status if result else None,
        "canonical_url": None,
        "checked_at": utc_iso(),
        "read_method": "mcp",
        "claim_verification": "unverified",
    }


def check_wiki_target(requested, result):
    """A successful transport can still have returned another MediaWiki article."""

    def title_from_url(url):
        parts = urlsplit(url or "")
        if parts.path.endswith("/index.php") and "title" in parse_qs(parts.query):
            return parse_qs(parts.query)["title"][0]
        if "/index.php/" in parts.path:
            return unquote(parts.path.split("/index.php/", 1)[1]) or None
        return None

    expected = title_from_url(requested)
    if not expected:
        return result
    actual_urls = [result.get("final_url"), result.get("canonical_url")]
    actual_titles = [title_from_url(url) for url in actual_urls if url]

    def normalize(value):
        return " ".join(value.replace("_", " ").split())

    if any(value and normalize(value) != normalize(expected) for value in actual_titles):
        result.update(
            success=False,
            error_type="invalid_content",
            retryable=False,
            content_target_status="mismatch",
            message="target_title_mismatch: 요청한 위키 문서와 반환된 문서 경로가 다릅니다. 정식 문서 URL을 확인하세요.",
        )
        result["warnings"] = list(
            dict.fromkeys([*result.get("warnings", []), "target_title_mismatch"])
        )
    else:
        result["content_target_status"] = "matched" if any(actual_titles) else "unverified"
    return result
