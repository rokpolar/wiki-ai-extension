"""Category-wide searches. Numeric comparisons use source rows from the same product."""

import json
import re
from collections import defaultdict


def catalog_request(q):
    volume = re.search(r"(\d+(?:\.\d+)?)\s*L\s*이하", q, re.I)
    gpu = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(?:그래픽카드|GPU)", q, re.I)
    if volume and gpu and "케이스" in q and re.search("sfx[- ]l", q, re.I):
        return "case", (float(volume[1]), float(gpu[1]))
    frame = re.search(r"가로\s*[·×x/]\s*세로\s*(\d+(?:\.\d+)?)\s*mm", q)
    thick = re.search(r"두께(?:는|가)?\s*(\d+(?:\.\d+)?)\s*mm\s*(?:까지|이하)", q)
    if frame and thick and "팬" in q:
        return "fan", (float(frame[1]), float(thick[1]))
    capacity = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB)\s*SSD", q, re.I)
    if capacity and "쓰기" in q and "비교" in q:
        return "ssd", (float(capacity[1]) * (1000 if capacity[2].lower() == "tb" else 1),)
    return None


def matches_fan(rows, size, max_height):
    triples = defaultdict(list)
    for row in rows:
        if not row["locator"].startswith("section/"):
            continue
        for m in re.finditer(
            r"(?<![.\d])(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*mm",
            row["body"],
        ):
            w, h, z = map(float, m.groups())
            triples[w, h, z].append(row)
    if len(triples) == 1:
        (w, h, z), refs = next(iter(triples.items()))
        if w == h == size and z <= max_height:
            return [(z, f"{w:g} × {h:g} × {z:g} mm", refs[:1])]
    if not triples:
        info = next((r for r in rows if r["locator"] == "infobox"), None)
        frame = re.search(r"^팬 크기: (\d+(?:\.\d+)?)\s*mm", info["body"], re.M) if info else None
        thicknesses = {}
        for r in rows:
            for sentence in re.split(r"(?<=다\.)|\n", r["body"]):
                if re.search(r"일반적인|대비|보다|비교|표준 팬", sentence):
                    continue
                for m in re.finditer(
                    r"두께(?:는|가)?\s*(\d+(?:\.\d+)?)\s*mm|(\d+(?:\.\d+)?)\s*mm\s*두께", sentence
                ):
                    thicknesses[float(m[1] or m[2])] = r
        if frame and float(frame[1]) == size and len(thicknesses) == 1:
            height, ref = next(iter(thicknesses.items()))
            if height <= max_height:
                return [(height, f"프레임 {size:g} mm · 두께 {height:g} mm", [info, ref])]
    return []


def matches_ssd(rows, capacity):
    speeds = defaultdict(list)
    for row in rows:
        loc = row["locator"]
        if loc.startswith("sku/"):
            sku = json.loads(row["body"])
            if sku.get("capacity_gb") == capacity and isinstance(
                sku.get("write_mbs"), (float, int)
            ):
                speeds[sku["write_mbs"]].append(row)
        elif loc.startswith("table/"):
            cells = json.loads(row["body"])
            label = next((h for h in cells if h.startswith("용량")), "")
            cell = cells.get(label, "").replace(",", "")
            if re.fullmatch(r"\d+(?:\.\d+)?", cell) and (unit := re.search("GB|TB", label, re.I)):
                cell += " " + unit[0]
            cap = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(TB|GB)", cell, re.I)
            if not cap or float(cap[1]) * (1000 if cap[2].upper() == "TB" else 1) != capacity:
                continue
            for header, cell in cells.items():
                if (
                    "쓰기" not in header
                    or "내구" in header
                    or "IOPS" in header.upper()
                    or "랜덤" in header
                    or "무작위" in header
                ):
                    continue
                if "읽기" in header:
                    pair = re.fullmatch(r"[\d,]+\s*/\s*([\d,]+)(?:\s*MB/s)?", cell)
                    cell = pair[1] if pair else ""
                m = re.fullmatch(r"([\d,]+)(?:\s*MB/s)?", cell)
                if m and ("MB/s" in header or "MB/s" in cell or "순차" in header):
                    speeds[int(m[1].replace(",", ""))].append(row)
    results = []
    for speed, refs in speeds.items():
        sku_refs = [r for r in refs if r["locator"].startswith("sku/")]
        selected = sku_refs or refs[:1]
        codes = [json.loads(r["body"]).get("sku") for r in sku_refs]
        label = f"{speed:,g} MB/s · {capacity:g} GB"
        if any(codes):
            label += " · " + ", ".join(dict.fromkeys(c for c in codes if c))
        results.append((-speed, label, selected))
    return results


def matches_case(rows, max_volume, min_length):
    found = []
    for row in rows:
        if not row["locator"].startswith("case-spec/"):
            continue
        spec = json.loads(row["body"])
        if spec["volume"] <= max_volume and spec["gpu"] >= min_length:
            found.append(
                (
                    spec["volume"],
                    f"{spec['volume']:g} L · GPU 한계 {spec['gpu']:g} mm · SFX-L · {spec['condition']}",
                    [row],
                )
            )
    if found:
        return found
    # Include prose-backed cases with a single unambiguous chassis volume and
    # a GPU-specific length. Keep installation qualifiers in the cited sentence.
    sections = [r for r in rows if r["locator"].startswith("section/")]
    psu = next((r for r in rows if re.search(r"SFX[-‑]L", r["body"], re.I)), None)
    if not psu:
        return []
    volumes = {}
    for r in rows:
        if r["locator"] == "infobox":
            match = re.search(r"^부피: (\d+(?:\.\d+)?)\s*L([^\n]*)", r["body"], re.M)
            if match:
                volumes[float(match[1])] = (r, match[0])
    lengths = []
    for r in sections:
        for line in re.split(r"(?<=[다.])\s+|\n", r["body"]):
            for m in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*L(?![a-z])", line, re.I):
                volumes[float(m[1])] = (r, line)
            if not re.search(r"GPU|그래픽\s*카드", line, re.I):
                continue
            m = re.search(r"(?:최대\s*)?길이(?:는|가|의)?\s*(?:최대\s*)?(\d+(?:\.\d+)?)\s*mm", line)
            if m and float(m[1]) >= min_length:
                lengths.append((float(m[1]), r, line))
    eligible = [v for v in volumes if v <= max_volume]
    if len(eligible) != 1 or not lengths:
        return []
    vol = eligible[0]
    vr, vc = volumes[vol]
    if len(volumes) > 1 and not re.search("제거|제외", vc):
        return []
    length, gr, gc = lengths[0]
    return [(vol, f"{vol:g} L · SFX-L · {vc} {gc}", [vr, gr, psu])]


def collection(db, request, trace, finish):
    category, args = request
    products = defaultdict(list)
    for row in db.execute(
        "SELECT e.* FROM evidence e JOIN catalog c USING(revision) WHERE c.category=? ORDER BY e.id",
        (category,),
    ):
        products[row["revision"]].append(row)
    items = []
    matched = set()
    for rev, rows in products.items():
        handler = {"case": matches_case, "fan": matches_fan, "ssd": matches_ssd}[category]
        for order, label, refs in handler(rows, *args):
            matched.add(rev)
            items.append((order, rows[0]["title"], label, refs))
    items.sort(key=lambda x: (x[0], x[1], x[2]))
    evidence = {r["id"]: r for *_, refs in items for r in refs}
    trace.append(
        {
            "action": "scan_category",
            "category": category,
            "documents": len(products),
            "matched": len(matched),
        }
    )
    if not items:
        return finish(
            "insufficient_evidence",
            f"{len(products)}개 문서에서 모든 필터를 확인할 수 있는 제품을 찾지 못했습니다.",
        )
    lines = [
        f"{len(products)}개 문서를 검사해 같은 제품에서 요청 조건을 확인한 {len(matched)}개 모델입니다. 나머지에는 조건 미충족과 사양 미기재가 포함됩니다."
    ]
    for _, title, label, refs in items:
        ids = ", ".join(str(k) for k in dict.fromkeys(r["id"] for r in refs))
        lines.append(f"{title} — {label} [{ids}]")
    return finish("answered", "\n".join(lines), list(evidence.values()))
