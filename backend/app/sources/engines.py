"""Bounded browser/PDF/OCR engines. Optional dependencies live in source_worker."""

import csv
import io
import subprocess
import tempfile
from pathlib import Path
from statistics import median

from app.core.config import settings
from app.integrations.http import FetchError, fetch, validate_public_url
from app.sources.readable import bound_result
from app.sources.specifications import candidate_metadata, extract_specifications


def browser_html(url):
    from playwright.sync_api import sync_playwright

    validate_public_url(url)
    total = 0
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(service_workers="block", accept_downloads=False)

        def route_request(route):
            nonlocal total
            try:
                # Fulfil every request through the IP-pinned client. Chromium never
                # resolves or directly connects to a source/subresource host.
                if route.request.method != "GET":
                    route.abort()
                    return
                remaining = settings.SOURCE_MAX_BYTES - total
                if remaining <= 0:
                    raise FetchError("RESPONSE_TOO_LARGE", "browser resource budget")
                result = fetch(route.request.url, timeout=15, max_bytes=remaining)
                total += len(result.content)
                if total > settings.SOURCE_MAX_BYTES:
                    raise FetchError("RESPONSE_TOO_LARGE", "browser resource budget")
                headers = {
                    k: v
                    for k, v in result.headers.items()
                    if k.lower()
                    not in {"content-encoding", "content-length", "transfer-encoding", "set-cookie"}
                }
                if result.url != route.request.url:
                    route.fulfill(status=302, headers={"location": result.url}, body="")
                    return
                if route.request.is_navigation_request() and not 200 <= result.status < 300:
                    raise FetchError("REMOTE_ERROR", f"HTTP {result.status}")
                route.fulfill(status=result.status, headers=headers, body=result.content)
            except Exception as exc:
                failures.append(exc)
                route.abort()

        context.route("**/*", route_request)
        context.route_web_socket("**/*", lambda socket: socket.close())
        # Block transports which bypass HTTP request interception.
        context.add_init_script(
            "WebSocket = undefined; EventSource = undefined; RTCPeerConnection = undefined;"
        )
        try:
            page = context.new_page()
            try:
                page.goto(url, wait_until="networkidle", timeout=30000)
            except Exception as exc:
                if failures:
                    raise failures[0] from exc
                raise
            text = page.content()
            if len(text.encode()) > settings.SOURCE_MAX_BYTES:
                raise ValueError("rendered_html_too_large")
            return text, page.url
        finally:
            context.close()
            browser.close()


def ocr_image(content, url, *, page_number=1):
    from PIL import Image

    with Image.open(io.BytesIO(content)) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("image_pixel_limit")
        image.load()
        image = image.convert("RGB")
        with tempfile.TemporaryDirectory(prefix="sff-ocr-") as directory:
            path = Path(directory) / "source.png"
            image.save(path)
            result = subprocess.run(
                ["tesseract", str(path), "stdout", "-l", "eng+kor", "tsv"],
                capture_output=True,
                check=True,
                timeout=40,
            )
    words = []
    for word in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t"):
        if not word.get("text", "").strip():
            continue
        words.append(word)
        if len(words) >= 10000:
            break
    # Tesseract can put label/value columns in different text blocks. Rejoin only
    # overlapping visual rows and keep every inferred boundary reviewable.
    lines = []
    for word in sorted(words, key=lambda w: int(w["top"]) + int(w["height"]) / 2):
        center = int(word["top"]) + int(word["height"]) / 2
        if lines and abs(center - lines[-1][0]) <= max(4, int(word["height"]) * 0.45):
            lines[-1][1].append(word)
        else:
            lines.append((center, [word]))
    rows, candidates, cells = [], [], []
    for index, (_, words) in enumerate(lines):
        if index >= 200:
            break
        words.sort(key=lambda w: int(w["left"]))
        text = " ".join(w["text"] for w in words)
        groups = [[]]
        gap = max(20, median(int(w["height"]) for w in words) * 2)
        for word in words:
            if (
                groups[-1]
                and int(word["left"]) - (int(groups[-1][-1]["left"]) + int(groups[-1][-1]["width"]))
                > gap
            ):
                groups.append([])
            groups[-1].append(word)
        row = [" ".join(w["text"] for w in group) for group in groups]
        rows.append(row)
        left, top = min(int(w["left"]) for w in words), min(int(w["top"]) for w in words)
        right = max(int(w["left"]) + int(w["width"]) for w in words)
        bottom = max(int(w["top"]) + int(w["height"]) for w in words)
        for column, group in enumerate(groups):
            cells.append(
                {
                    "row": index,
                    "column": column,
                    "text": row[column],
                    "bbox": [
                        min(int(w["left"]) for w in group),
                        top,
                        max(int(w["left"]) + int(w["width"]) for w in group),
                        bottom,
                    ],
                }
            )
        for column in range(1, len(row)) if len(row) > 1 else [0]:
            candidates.append(
                {
                    "raw_text": text,
                    "raw_label": row[0] if column else "",
                    "raw_value": row[column],
                    **candidate_metadata(row[0] if column else "", row[column]),
                    "requires_review": True,
                    "confidence": min(float(w["conf"]) for w in words),
                    "method": "ocr",
                    "locator": {
                        "url": url,
                        "page": page_number,
                        "table_id": f"page-{page_number}",
                        "row": index,
                        "column": column,
                        "bbox": [left, top, right, bottom],
                    },
                }
            )
    return {
        "spec_tables": [
            {
                "table_id": f"page-{page_number}",
                "page": page_number,
                "rows": rows,
                "cells": cells,
                "kind": "ocr",
                "requires_review": True,
            }
        ],
        "spec_candidates": candidates,
        "warnings": ["ocr_layout_requires_review"],
        "claim_verification": "unverified",
    }


def pdf_evidence(content, url, page_start):
    import pdfplumber

    tables, candidates, warnings = [], [], []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        count = len(pdf.pages)
        if page_start > count:
            raise ValueError("page_start_out_of_range")
        end = min(page_start + settings.SOURCE_PDF_PAGE_LIMIT - 1, count)
        for number in range(page_start, end + 1):
            page = pdf.pages[number - 1]
            found = page.find_tables()[:40]
            inferred = False
            if not found and not page.images:
                found = page.find_tables(
                    {"vertical_strategy": "text", "horizontal_strategy": "text"}
                )[:40]
                inferred = bool(found)
            for ti, table in enumerate(found):
                rows = table.extract()[:200]
                tables.append(
                    {
                        "table_id": f"page-{number}-table-{ti}",
                        "rows": rows,
                        "kind": "pdf_table",
                        "page": number,
                        "bbox": table.bbox,
                        "cells": [
                            {"row": ri, "column": ci, "bbox": cell}
                            for ri, row in enumerate(table.rows[:200])
                            for ci, cell in enumerate(row.cells)
                        ],
                    }
                )
                for ri, row in enumerate(rows):
                    for ci, value in enumerate(row[1:], 1):
                        if row[0] and value:
                            candidates.append(
                                {
                                    "raw_label": row[0],
                                    "raw_value": value,
                                    **candidate_metadata(row[0], value),
                                    "model_column": rows[0][ci]
                                    if len(row) > 2 and ci < len(rows[0])
                                    else None,
                                    "requires_review": inferred or len(row) > 2,
                                    "method": "pdf_table",
                                    "locator": {
                                        "url": url,
                                        "page": number,
                                        "row": ri,
                                        "column": ci,
                                        "table_id": f"page-{number}-table-{ti}",
                                        "bbox": table.rows[ri].cells[ci] or table.bbox,
                                    },
                                }
                            )
            if not found and (not (page.extract_text() or "").strip() or page.images):
                with tempfile.TemporaryDirectory(prefix="sff-pdf-") as directory:
                    source, output = Path(directory) / "source.pdf", Path(directory) / "page"
                    source.write_bytes(content)
                    subprocess.run(
                        [
                            "pdftoppm",
                            "-f",
                            str(number),
                            "-l",
                            str(number),
                            "-scale-to",
                            "3500",
                            "-singlefile",
                            "-png",
                            str(source),
                            str(output),
                        ],
                        check=True,
                        capture_output=True,
                        timeout=40,
                    )
                    ocr = ocr_image(
                        output.with_suffix(".png").read_bytes(), url, page_number=number
                    )
                tables.extend(ocr["spec_tables"])
                candidates.extend(ocr["spec_candidates"])
                warnings.extend(ocr["warnings"])
            elif not found:
                tables.append(
                    {
                        "table_id": f"page-{number}",
                        "kind": "pdf_text",
                        "page": number,
                        "rows": [[line] for line in (page.extract_text() or "").splitlines()[:200]],
                    }
                )
                warnings.append("pdf_text_layout_requires_review")
    return {
        "spec_tables": tables,
        "spec_candidates": candidates,
        "warnings": warnings,
        "page_start": page_start,
        "page_end": end,
        "page_count": count,
        "next_page": end + 1 if end < count else None,
        "claim_verification": "unverified",
    }


def extract(url, *, page_start=1, render=False):
    if render:
        html, final = browser_html(url)
        result = extract_specifications(html, final)
        kind = "browser"
    else:
        fetched = fetch(url, max_bytes=settings.SOURCE_MAX_BYTES, timeout=30)
        if not 200 <= fetched.status < 300:
            raise FetchError("REMOTE_ERROR", f"HTTP {fetched.status}")
        final = fetched.url
        mime = fetched.headers.get("content-type", "").split(";")[0].lower()
        if mime == "application/pdf" or fetched.content.startswith(b"%PDF-"):
            result, kind = pdf_evidence(fetched.content, final, page_start), "pdf"
        elif mime.startswith("image/"):
            result, kind = ocr_image(fetched.content, final), "ocr"
        else:
            result, kind = extract_specifications(fetched.text, final), "html"
    result.update(source_url=url, final_url=final, read_method=kind)
    return bound_result(result)
