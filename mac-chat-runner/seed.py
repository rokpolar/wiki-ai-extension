"""Read a fixed XLSX seed allowlist without modifying the source workbook."""

import hashlib
import posixpath
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

# This module has no third-party dependencies and is also shipped in the server image.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.collection.seed_contract import identity_key  # noqa: E402
from app.collection.seed_contract import validate_manifest as validate_manifest  # noqa: E402

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
CATEGORIES = {
    "Case": "case",
    "Motherboard": "motherboard",
    "CPU cooler": "cpu_cooler",
    "Fan": "fan",
    "PSU": "psu",
    "GPU": "gpu",
    "CPU": "cpu",
    "RAM": "ram",
    "SSD": "ssd",
    "HDD": "hdd",
    "Accessory": "accessory",
}
HEADERS = [
    "category",
    "manufacturer",
    "product_name",
    "model",
    "priority",
    "official_source_url",
    "source_level",
    "wiki_status",
    "wiki_match_title",
    "identity_status",
    "research_status",
    "queue_action",
    "note",
]


def load_seed(path: Path) -> dict:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    with ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [
                "".join(t.text or "" for t in si.findall(".//m:t", NS))
                for si in root.findall("m:si", NS)
            ]
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        sheet = next(
            (
                s
                for s in workbook.findall("m:sheets/m:sheet", NS)
                if s.attrib["name"] == "Seed products"
            ),
            None,
        )
        if sheet is None:
            raise ValueError("Seed products 시트가 없습니다.")
        relations = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        target = next(
            r.attrib["Target"] for r in relations if r.attrib["Id"] == sheet.attrib[REL]
        )
        member = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath("xl/" + target)
        )
        root = ET.fromstring(archive.read(member))
        rows = []
        for row in root.findall("m:sheetData/m:row", NS):
            values = {}
            for cell in row.findall("m:c", NS):
                if cell.find("m:f", NS) is not None:
                    raise ValueError(
                        f"수식이 있는 셀은 자동 실행하지 않습니다: {cell.attrib['r']}"
                    )
                col = "".join(c for c in cell.attrib["r"] if c.isalpha())
                value = cell.findtext("m:v", default="", namespaces=NS)
                if cell.attrib.get("t") == "s":
                    value = shared[int(value)]
                elif cell.attrib.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in cell.findall(".//m:t", NS))
                values[col] = value
            if any(values.values()):
                rows.append(
                    (
                        int(row.attrib["r"]),
                        [values.get(chr(65 + i), "") for i in range(13)],
                    )
                )
    if not rows or rows[0][1] != HEADERS:
        raise ValueError("Seed products 헤더가 예상 형식과 다릅니다.")
    products, seen = [], set()
    for number, values in rows[1:]:
        product = {
            key: value.strip() for key, value in zip(HEADERS, values, strict=True)
        }
        if product["category"] not in CATEGORIES:
            raise ValueError(f"지원하지 않는 category: 행 {number}")
        if not all(
            product[k].strip() for k in ("manufacturer", "product_name", "model")
        ):
            raise ValueError(f"제품 식별 값이 비었습니다: 행 {number}")
        if product["queue_action"] not in {"new_draft_candidate", "update_review"}:
            raise ValueError(f"지원하지 않는 queue_action: 행 {number}")
        key = tuple(
            identity_key(product[k]) for k in ("category", "manufacturer", "model")
        )
        if not key[1] or not key[2]:
            raise ValueError(f"제품 식별 값이 비었습니다: 행 {number}")
        if key in seen:
            raise ValueError(f"중복 모델이 있습니다: 행 {number}")
        seen.add(key)
        product.update(
            category=CATEGORIES[product["category"]],
            source_row=number,
            seed_id=f"seed:{digest[:16]}:{number}",
        )
        products.append(product)
    if not products:
        raise ValueError("실행할 제품이 없습니다.")
    return {
        "path": str(path.resolve()),
        "sha256": digest,
        "sheet": "Seed products",
        "products": products,
    }
