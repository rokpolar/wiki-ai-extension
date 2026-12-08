"""Build an immutable local search index from an anonymous MediaWiki revisions response."""

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
from pathlib import Path

import mwparserfromhell

from app.audit.checks import inspect
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.wiki_record import read

REVISION_IDS = (921, 920, 925, 806, 821, 840)
API = "https://sffwiki.org/api.php"
SCHEMA = "3"
SUPPORTED_SCHEMAS = {"2", SCHEMA}
COLUMNS = "id,title,revision,locator,body,slots,height,scope,mode,gpu_length"


def normalize(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def evidence(page, catalog):
    rev = page["revisions"][0]
    text = rev["slots"]["main"]["content"]
    title, revision = page["title"], rev["revid"]
    article = inspect({"page_title": title, "wikitext": text})
    if article.kind != "product":
        return
    snapshot = PageSnapshot(title, True, revision, None, text, "", page["pageid"])
    parsed = read(snapshot, {"category": article.category})
    record = parsed["record"]
    visible = {
        k: v
        for k, v in parsed["infobox_fields"].items()
        if v and k not in {"제품 데이터", "사진", "문서 상태"} and "<nowiki>" not in str(v)
    }
    names = [title, visible.get("이름"), record.get("model"), *(record.get("aliases") or [])]
    usable = parsed["projection_valid"] and not record.get("source_conflicts")
    skus = (
        [{k: v for k, v in row.items() if k != "source_ids"} for row in record["skus"]]
        if usable
        else []
    )
    facts = (
        {"fields": record["fields"], "configurations": record["configurations"]} if usable else {}
    )
    catalog.append(
        (
            revision,
            article.category,
            json.dumps([n for n in names if isinstance(n, str) and n], ensure_ascii=False),
            json.dumps(facts, ensure_ascii=False),
        )
    )
    description = (
        title + "\n" + "\n".join(f"{k}: {v}" for k, v in visible.items() if k != "SKU 사양")
    )
    yield title, revision, "infobox", description, None, None, None, None, None
    for i, sku in enumerate(skus):
        yield (
            title,
            revision,
            f"sku/{i}",
            json.dumps(sku, ensure_ascii=False),
            None,
            None,
            None,
            None,
            None,
        )
    if usable and article.category == "case":
        variants = [
            v for v in record["revisions"] if v.get("fields") or v.get("configurations")
        ] or [{}]
        for vi, variant in enumerate(variants):
            fields = {**record["fields"], **variant.get("fields", {})}
            volume = fields.get("volume", {}).get("value")
            supports = [
                item.get("value")
                for item in fields.get("psu_support", {}).get("items", [])
                if isinstance(item, dict)
            ]
            if not isinstance(volume, (float, int)) or "sfx_l" not in supports:
                continue
            for ci, cfg in enumerate(variant.get("configurations", []) or record["configurations"]):
                length = cfg.get("gpu_max_length", {}).get("value")
                if not isinstance(length, (float, int)):
                    continue
                condition = " · ".join(
                    str(x)
                    for x in (
                        variant.get("name"),
                        cfg.get("name"),
                        cfg.get("condition"),
                        fields["volume"].get("condition"),
                    )
                    if x
                )
                if re.search(
                    r"(?<![A-Za-z])ATX\s*(?:PSU|파워)|SFX[- ]?L\s*(?:미지원|제외)", condition, re.I
                ):
                    continue
                spec = {"volume": volume, "gpu": length, "psu": "SFX-L", "condition": condition}
                yield (
                    title,
                    revision,
                    f"case-spec/{vi}/{ci}",
                    json.dumps(spec, ensure_ascii=False),
                    None,
                    None,
                    None,
                    None,
                    None,
                )
    if article.category == "ssd":
        for ti, table in enumerate(
            re.findall(r"^\{\|[^\n]*\n(.*?)^\|\}", article.body, re.M | re.S)
        ):
            headers = []
            for li, line in enumerate(table.splitlines()):
                if line.startswith("!"):
                    headers = [c.strip() for c in line[1:].split("!!")]
                elif line.startswith("|") and "||" in line:
                    cells = [c.strip() for c in line[1:].split("||")]
                    if any(h.startswith("용량") for h in headers) and len(headers) == len(cells):
                        yield (
                            title,
                            revision,
                            f"table/{ti}/{li}",
                            json.dumps(dict(zip(headers, cells, strict=False)), ensure_ascii=False),
                            None,
                            None,
                            None,
                            None,
                            None,
                        )
    for i, section in enumerate(mwparserfromhell.parse(article.body).get_sections(flat=True)):
        headings = section.filter_headings()
        heading = str(headings[0].title).strip() if headings else "개요"
        if headings:
            section.remove(headings[0])
        if heading in {"출처", "이미지 출처", "각주"}:
            continue
        for ref in list(section.filter_tags(matches=lambda tag: str(tag.tag) == "ref")):
            if section.contains(ref):
                section.remove(ref)
        body = section.strip_code().strip()
        if body:
            yield title, revision, f"section/{i}/{heading}", body, None, None, None, None, None

    # A revision-specific or conflicted configuration needs its own applicability rules.
    if (
        article.category != "case"
        or not parsed["projection_valid"]
        or record["source_conflicts"]
        or record["revisions"]
    ):
        return
    for i, config in enumerate(record["configurations"]):
        name = config.get("name", "")
        condition = config.get("condition", "")
        limit = config.get("cpu_cooler_max_height") or {}
        value = limit.get("value")
        mode_match = re.fullmatch(r"\s*(\d+)\s*슬롯\s*GPU\s*구성\s*", name, re.I)
        if not mode_match or not condition or limit.get("unit") != "mm":
            continue
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            continue
        slots = int(mode_match[1])
        # Only the compared slot count can differ. Keep every other condition.
        counts = re.findall(r"(\d+)\s*슬롯", condition)
        if any(int(count) != slots for count in counts):
            continue
        scope = re.sub(r"\d+\s*슬롯", "{slots}슬롯", condition).strip()
        body = f"{name} · {condition} · CPU 쿨러 최대 높이 {value} mm"
        gpu = config.get("gpu_max_length") or {}
        length = gpu.get("value")
        if (
            gpu.get("unit") != "mm"
            or type(length) not in (int, float)
            or not math.isfinite(length)
            or length <= 0
        ):
            length = None
        if length is not None:
            body += f" · GPU 최대 길이 {length} mm"
        yield (
            title,
            revision,
            f"configurations/{i}",
            body,
            slots,
            value,
            scope,
            name,
            length,
        )


def index_version(db):
    # Hash stored values so SQLite numeric affinity is identical at build and validation.
    rows = list(
        db.execute(
            "SELECT title,revision,locator,body,slots,height,scope,mode,gpu_length "
            "FROM evidence ORDER BY id"
        )
    )
    catalog = list(
        db.execute("SELECT revision,category,names,facts FROM catalog ORDER BY revision")
    )
    documents = list(
        db.execute("SELECT pageid,revision,title,raw_hash FROM documents ORDER BY pageid")
    )
    return hashlib.sha256(
        json.dumps([SCHEMA, rows, catalog, documents], ensure_ascii=False).encode()
    ).hexdigest()


def build(raw: bytes, target: Path, expected=(), *, allow_empty=False):
    data = json.loads(raw)
    pages = data["query"]["pages"]
    seen = set()
    page_ids = set()
    rows = []
    catalog = []
    documents = []
    for page in pages:
        if page.get("ns") != 0 or len(page.get("revisions", [])) != 1:
            raise ValueError("공개 제품 판본 한 개가 필요합니다.")
        rev = page["revisions"][0]
        if rev["revid"] in seen or page["pageid"] in page_ids:
            raise ValueError("중복 페이지 또는 판본")
        if any(type(value) is not int or value <= 0 for value in [page["pageid"], rev["revid"]]):
            raise ValueError("페이지와 판본 ID는 양의 정수여야 합니다.")
        seen.add(rev["revid"])
        page_ids.add(page["pageid"])
        documents.append(
            (
                page["pageid"],
                rev["revid"],
                page["title"],
                hashlib.sha256(rev["slots"]["main"]["content"].encode()).hexdigest(),
            )
        )
        rows.extend(evidence(page, catalog))
    if (not rows and not allow_empty) or (expected and seen != set(expected)):
        raise ValueError("자료가 비었거나 요청한 판본과 다릅니다.")
    rows.sort(key=lambda row: (row[1], row[2]))
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        db = sqlite3.connect(path)
        try:
            db.executescript("""
                CREATE TABLE evidence(id INTEGER PRIMARY KEY, title TEXT, revision INTEGER,
                    locator TEXT, body TEXT, slots INTEGER, height REAL, scope TEXT, mode TEXT, gpu_length REAL);
                CREATE INDEX by_revision ON evidence(revision, slots);
                CREATE VIRTUAL TABLE search USING fts5(title,body);
                CREATE TABLE catalog(revision INTEGER PRIMARY KEY, category TEXT, names TEXT, facts TEXT);
                CREATE TABLE documents(pageid INTEGER PRIMARY KEY, revision INTEGER UNIQUE, title TEXT UNIQUE, raw_hash TEXT NOT NULL);
                CREATE TABLE manifest(version TEXT, schema_version TEXT);
            """)
            db.executemany("INSERT INTO documents VALUES(?,?,?,?)", documents)
            db.executemany("INSERT INTO catalog VALUES(?,?,?,?)", catalog)
            db.executemany("INSERT INTO evidence VALUES(NULL,?,?,?,?,?,?,?,?,?)", rows)
            db.execute("INSERT INTO search(rowid,title,body) SELECT id,title,body FROM evidence")
            version = index_version(db)
            db.execute("INSERT INTO manifest VALUES(?,?)", (version, SCHEMA))
            db.commit()
        finally:
            db.close()
        os.replace(path, target)
    finally:
        path.unlink(missing_ok=True)
    return version


def main():
    import requests

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--fetch-demo", type=Path, metavar="RAW_JSON")
    args = parser.parse_args()
    if args.snapshot:
        raw = args.snapshot.read_bytes()
    else:
        response = requests.get(
            API,
            params={
                "action": "query",
                "prop": "revisions",
                "revids": "|".join(map(str, REVISION_IDS)),
                "rvprop": "ids|content",
                "rvslots": "main",
                "format": "json",
                "formatversion": 2,
                "maxlag": 5,
            },
            timeout=20,
        )
        response.raise_for_status()
        raw = response.content
    version = build(raw, args.index, REVISION_IDS if args.fetch_demo else ())
    if args.fetch_demo:
        args.fetch_demo.parent.mkdir(parents=True, exist_ok=True)
        args.fetch_demo.write_bytes(raw)
    print(version)


if __name__ == "__main__":
    main()
