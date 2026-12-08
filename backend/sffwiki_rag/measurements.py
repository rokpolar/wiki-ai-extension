"""Answer dimensional questions using the field for that axis and its installation scope."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass

from sffwiki_rag.index import normalize


@dataclass
class Product:
    row: object
    fields: dict
    configs: list

    @property
    def title(self):
        return self.row["title"]

    @property
    def ref(self):
        return f"[{self.row['id']}]"


def quantity(fields, key, unit):
    fact = fields.get(key, {})
    value = fact.get("value")
    return value if type(value) in (int, float) and fact.get("unit") == unit else None


def limits(product, key):
    return [
        (c["name"], c.get("condition", ""), v)
        for c in product.configs
        if (v := quantity(c, key, "mm")) is not None
    ]


def mode_line(product, key, requested):
    return [
        f"{name}({condition or '문서 기본 조건'}) {limit:g} − {requested:g} = {limit-requested:g} mm"
        for name, condition, limit in limits(product, key)
    ]


def baffle_limits(db, case):
    """Resolve an explicit pair of alternate lengths against the same revision's base modes."""
    standard = {
        (n.split("슬롯")[0], v) for n, c, v in limits(case, "gpu_max_length") if "배플 미포함" in c
    }
    if len(standard) < 2:
        return [], []
    pattern = (
        r"GPU 배플을 사용하지 않을 때 (\d+)슬롯 구성에서 길이 최대 (\d+(?:\.\d+)?) mm, "
        r"(\d+)슬롯 구성에서 최대 (\d+(?:\.\d+)?) mm로 안내한다\.\s*"
        r"GPU 배플을 포함하는 조건에서는 각각 (\d+(?:\.\d+)?) mm와 (\d+(?:\.\d+)?) mm"
    )
    for row in db.execute(
        "SELECT * FROM evidence WHERE revision=? AND locator LIKE 'section/%' AND body LIKE '%GPU 배플%'",
        (case.row["revision"],),
    ):
        match = re.search(pattern, row["body"])
        if match and {(match[1], float(match[2])), (match[3], float(match[4]))} <= standard:
            return [(match[1], float(match[5])), (match[3], float(match[6]))], [row]
    return [], []


def measurements(db, q, rows, trace, finish):
    groups = defaultdict(list)
    for row in rows:
        if row["locator"] != "infobox":
            continue
        cat, names, data = db.execute(
            "SELECT category,names,facts FROM catalog WHERE revision=?",
            (row["revision"],),
        ).fetchone()
        if not any(
            len(normalize(n)) >= 4 and normalize(n) in normalize(q) for n in json.loads(names)
        ):
            continue
        facts = json.loads(data)
        groups[cat].append(Product(row, facts.get("fields", {}), facts.get("configurations", [])))
    cases = groups["case"]
    case = cases[0] if len(cases) == 1 else None
    cooler = groups["cpu_cooler"][0] if len(groups["cpu_cooler"]) == 1 else None
    gpu = groups["gpu"][0] if len(groups["gpu"]) == 1 else None
    fan = groups["fan"][0] if len(groups["fan"]) == 1 else None

    def report(action, status, message, products, extra=()):
        refs = {r["id"]: r for r in [*(p.row for p in products), *extra]}
        trace.append({"action": action, "ids": list(refs)})
        return finish(status, message, list(refs.values()))

    for row in rows:
        if row["locator"].startswith("sku/"):
            sku = json.loads(row["body"])
            code = sku.get("sku", "")
            option = sku.get("option", "")
            kit = re.search(r"(\d+)\s*[×xX]\s*(\d+)\s*GB", option)
            if (
                code
                and code.lower() in q.lower()
                and kit
                and sku.get("capacity_gb") == int(kit[1]) * int(kit[2])
            ):
                return report(
                    "exact_memory_kit",
                    "answered",
                    f"{code}는 {row['title']}의 {kit[2]} GB 모듈 {kit[1]}장 키트로, 합계 {sku['capacity_gb']} GB입니다 [{row['id']}].",
                    [],
                    [row],
                )
    quoted = re.findall(r"[‘'`“]([^’'`”]+)[’'`”]", q)
    if case and "같은" in q and len(quoted) == 2:
        names = json.loads(
            db.execute(
                "SELECT names FROM catalog WHERE revision=?", (case.row["revision"],)
            ).fetchone()[0]
        )
        if all(normalize(label) in {normalize(n) for n in names} for label in quoted):
            return report(
                "compare_aliases",
                "answered",
                f"네. 두 표기는 같은 위키 제품을 가리킵니다. 문서 제목은 {case.title}이고 인포박스에 표시된 이름은 {quoted[0] if quoted[1]==case.title else quoted[1]}입니다 {case.ref}.",
                [case],
            )
    if len(groups["cpu"]) == 2 and "소켓" in q and "TDP" in q.upper():
        cpus = groups["cpu"]
        if all(
            p.fields.get("socket", {}).get("value")
            and quantity(p.fields, "rated_tdp", "W") is not None
            for p in cpus
        ):
            lines = [
                f"{p.title}: {p.fields['socket']['value']}, TDP {quantity(p.fields,'rated_tdp','W'):g} W {p.ref}"
                for p in cpus
            ]
            return report(
                "compare_cpu_specs",
                "answered",
                " / ".join(lines)
                + ". 기존 메인보드의 정확한 모델·CPU 지원 목록과 BIOS 버전, 쿨러의 소켓 장착 키트와 냉각 성능을 확인해야 재사용 여부를 판단할 수 있습니다.",
                cpus,
            )
    if (
        case
        and "두께" in q
        and "슬롯" in q
        and (m := re.search(r"두께(?:가|는)?\s*(\d+(?:\.\d+)?)\s*mm", q))
    ):
        requested = float(m[1])
        values = limits(case, "gpu_max_thickness")
        if not values:
            return report(
                "check_gpu_thickness",
                "partial",
                f"{case.title} 문서에는 GPU 슬롯 수가 표시되지만, 이 구성의 GPU 허용 두께(mm)를 확인할 수 없습니다 {case.ref}. "
                f"카드 두께 {requested:g} mm의 장착 여부는 미확정입니다. 제조사 매뉴얼의 GPU 최대 두께(mm), 측정 기준면, 측판·전원 커넥터 여유와 실제 카드의 돌출부를 확인하세요.",
                [case],
            )
        return report(
            "check_gpu_thickness",
            "answered",
            "GPU 두께 축에 한정한 여유입니다. "
            + " / ".join(mode_line(case, "gpu_max_thickness", requested))
            + case.ref,
            [case],
        )

    if case and cooler and (height := quantity(cooler.fields, "total_height", "mm")) is not None:
        lines = mode_line(case, "cpu_cooler_max_height", height)
        if lines and ("높이" in q or "공간" in q):
            calc = (
                f"{cooler.title} 전체 높이 {height:g} mm {cooler.ref}. "
                + case.title
                + " 쿨러 높이 여유: "
                + " / ".join(lines)
                + case.ref
            )
            if len(groups["cpu"]) == 1 and "소켓" in q:
                cpu = groups["cpu"][0]
                socket = cpu.fields.get("socket", {}).get("value")
                sockets = [
                    i.get("value")
                    for i in cooler.fields.get("sockets", {}).get("items", [])
                    if isinstance(i, dict)
                ]
                if socket and sockets:
                    verdict = (
                        "표기된 소켓 규격을 충족합니다."
                        if socket in sockets
                        else "소켓이 달라 이 조합을 쓸 수 없습니다."
                    )
                    return report(
                        "socket_and_height",
                        "answered",
                        f"{cpu.title}: {socket} {cpu.ref}. {cooler.title}: {', '.join(sockets)} {cooler.ref}. {verdict} "
                        + calc,
                        [cpu, cooler, case],
                    )
            if not groups["cpu"]:
                return report("cooler_clearance", "answered", calc, [case, cooler])
    if (
        len(cases) >= 2
        and "길이" in q
        and "여유" in q
        and (m := re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(?:그래픽카드|GPU)", q, re.I))
    ):
        requested = float(m[1])
        entries = []
        extra = []
        for item in cases:
            lines = mode_line(item, "gpu_max_length", requested)
            if not lines:
                continue
            base_max = max(v for _, _, v in limits(item, "gpu_max_length"))
            desc = " / ".join(lines) + item.ref
            alternate, refs = baffle_limits(db, item)
            if alternate:
                extra.extend(refs)
                for slots, value in alternate:
                    desc += f" / {slots}슬롯(배플 포함) {value:g} − {requested:g} = {value-requested:g} mm [{refs[0]['id']}]"
                    base_max = max(base_max, value)
            entries.append(
                (
                    base_max - requested,
                    item.title,
                    desc,
                )
            )
        entries.sort(reverse=True)
        if len(entries) == len(cases):
            best = ", ".join(t for v, t, _ in entries if v == entries[0][0])
            return report(
                "compare_gpu_clearance",
                "answered",
                "아래에 인용한 설치 조건 중 최대 길이 여유는 "
                + best
                + "입니다.\n"
                + "\n".join(t + " · " + line for _, t, line in entries),
                cases,
                extra,
            )

    if case and gpu and all(k in q for k in ("길이", "높이", "두께")):
        axes = (
            ("길이", "length", "gpu_max_length"),
            ("높이", "height", "gpu_max_height"),
            ("두께", "thickness", "gpu_max_thickness"),
        )
        lines = []
        for label, actual, key in axes:
            size = quantity(gpu.fields, actual, "mm")
            slots = quantity(gpu.fields, "slot_width", "슬롯")
            part = (
                f"{size:g} mm"
                if size is not None
                else (f"{slots:g}슬롯, mm 미기재" if label == "두께" and slots else "미기재")
            )
            values = mode_line(case, key, size) if size is not None else []
            line = (
                " / ".join(values)
                if values
                else "케이스 허용치와 카드 실치수(mm)를 매뉴얼 또는 실측으로 확인"
            )
            lines.append(f"{label}: 카드 {part} {gpu.ref} · {line} {case.ref}")
        return report(
            "compare_gpu_axes",
            "partial",
            "\n".join(lines) + "\n전원 커넥터와 케이블의 돌출 공간도 확인하세요.",
            [case, gpu],
        )
    if case and "모델" not in q and re.search("어느 표기|어떤 표기|알려줘야", q):
        return report(
            "clarify_card",
            "needs_clarification",
            f"카드 뒷면 라벨의 제조사·정확한 모델 번호와 길이, 높이, 두께(mm) 또는 슬롯 표기를 알려 주세요. {case.title}의 트레이 모드·배플 사용 여부, 보조전원 커넥터와 케이블 여유도 확인해야 합니다 {case.ref}.",
            [case],
        )
    if case and "길이" in q and "슬롯" not in q and ("조건" in q or "제한" in q):
        values = limits(case, "gpu_max_length")
        if len(values) > 1 and any(f"{v:g}" in q for _, _, v in values):
            msg = " / ".join(f"{n}({c}): {v:g} mm" for n, c, v in values)
            alternate, refs = baffle_limits(db, case)
            additional = ""
            if alternate:
                additional = (
                    " 배플을 포함하면 "
                    + " / ".join(f"{n}슬롯 {v:g} mm" for n, v in alternate)
                    + f"입니다 [{refs[0]['id']}]."
                )
            return report(
                "explain_configuration",
                "answered",
                case.title
                + "의 구성별 길이 제한은 "
                + msg
                + f"입니다 {case.ref}. 트레이 모드와 배플 장착 여부를 확인한 뒤 해당 행을 적용하세요."
                + additional,
                [case],
                refs,
            )
    if case and "버전" in q and re.search("구별|확인|다르", q):
        sku = defaultdict(list)
        refs = []
        for r in db.execute(
            "SELECT * FROM evidence WHERE revision=? AND locator LIKE 'sku/%'",
            (case.row["revision"],),
        ):
            data = json.loads(r["body"])
            hw = data.get("hardware_revision")
            if hw and data.get("sku"):
                sku[hw].append(data["sku"])
                refs.append(r)
        if len(sku) > 1:
            prose = [
                r for r in rows if r["locator"].startswith("section/") and "라이저" in r["body"]
            ]
            if prose:
                lines = [f"{k}: {', '.join(items)}" for k, items in sku.items()]
                return report(
                    "resolve_hardware_revision",
                    "answered",
                    case.title
                    + "의 동봉 PCIe 라이저 버전별 모델 번호입니다.\n"
                    + "\n".join(lines)
                    + f"\n판매자에게 박스나 본체의 정확한 모델 번호, 실제 동봉 라이저 케이블의 세대 표기와 사진을 확인하세요. 케이블이 교체됐을 수 있습니다 [{prose[0]['id']}].",
                    [case],
                    refs + prose[:1],
                )

    if fan and ("소음" in q or "dba" in q.lower()) and re.search("내 (?:방|위치)|책상|청취", q):
        noise = re.search(r"^최대 소음도: (.+)$", fan.row["body"], re.M)
        if noise:
            return report(
                "separate_measured_noise",
                "partial",
                f"{fan.title} 문서의 제조사 최대 소음 표기는 {noise[1]}입니다 {fan.ref}. 책상에서 듣는 소음은 이 값으로 산출할 수 없습니다. 실제 회전수, 팬과의 거리, 케이스와 방의 반사·배경 소음이 달라지므로 해당 위치에서 측정해야 합니다.",
                [fan],
            )
    if fan and "두께" in q:
        condition = fan.fields.get("size", {}).get("condition", "")
        m = re.search(r"두께\s*(\d+(?:\.\d+)?)\s*mm", condition)
        thickness = quantity(fan.fields, "thickness", "mm") or (float(m[1]) if m else None)
        budget = re.search(r"(?:합쳐|합계|합산)\s*(\d+(?:\.\d+)?)\s*mm", q)
        if thickness and budget and "라디에이터" in q:
            total = float(budget[1])
            remaining = total - thickness
            msg = f"주어진 합계 {total:g} mm − {fan.title}의 팬 두께 {thickness:g} mm {fan.ref} = {remaining:g} mm입니다."
            return report(
                "radiator_budget",
                "answered",
                msg
                + (
                    " 라디에이터가 들어갈 공간이 없습니다."
                    if remaining <= 0
                    else " 이 값이 라디에이터 두께의 상한입니다."
                ),
                [fan],
            )
        if thickness and re.search("두께가 몇|두께는 몇", q):
            return report(
                "fan_thickness",
                "answered",
                f"{fan.title} 두께는 {thickness:g} mm입니다 {fan.ref}.",
                [fan],
            )
    return None
