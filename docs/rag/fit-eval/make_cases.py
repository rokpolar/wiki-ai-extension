"""Read displayed source values and fix 20 height-only evaluation questions."""

import argparse
import json
import re
import sqlite3
from decimal import Decimal
from pathlib import Path


ROWS = (
    (
        "chopin",
        (1984,),
        2101,
        "InWin Chopin MAX에 Be quiet! Pure Rock LP를 넣을 거야. 쿨러 높이와 케이스 허용치, 여유를 비교해서 높이만 판정해 줘.",
    ),
    (
        "chopin",
        (1984,),
        2181,
        "ID-COOLING IS-50X V3 그대로 InWin Chopin MAX 측판을 닫을 수 있어? 높이 기준으로 각각 몇 mm이고 차이는 얼마야?",
    ),
    (
        "chopin",
        (1984,),
        "5.4 cm",
        "InWin Chopin MAX 기본형에서 실측 쿨러 높이가 5.4 cm야. 높이 한계와 딱 맞는지, 여유가 있는지 알려 줘.",
    ),
    (
        "chopin",
        (2001, 1984),
        "46 mm",
        "46 mm 높이의 공랭 쿨러 하나를 InWin Chopin Pro와 InWin Chopin MAX에 각각 써 보려고 해. 두 케이스의 허용 높이와 남거나 넘치는 양을 따로 적어 줘.",
    ),
    (
        "mood",
        (1621,),
        2181,
        "Fractal Design Mood 기본 공랭 구성에서 ID-COOLING IS-50X V3를 그대로 쓰면 높이가 남아? 양쪽 사양과 차이를 알려 줘.",
    ),
    (
        "mood",
        (1621,),
        2506,
        "Fractal Design Mood 기본 공랭에 Be quiet! Dark Rock TF 2를 넣는다고 가정해. 위키 수치 기준으로 쿨러 높이가 몇 mm 남거나 초과해?",
    ),
    (
        "mood",
        (1621,),
        "11.4 cm",
        "공랭 쿨러 끝까지 재니 높이가 11.4 cm였어. Fractal Design Mood 기본 공랭의 상한을 mm로 알려 주고 높이만 판정해 줘.",
    ),
    (
        "mood",
        (1621,),
        "115 mm",
        "Fractal Design Mood 공랭 구성에 115 mm 높이 쿨러를 달려 해. 여유 높이와 비교해서 몇 mm 차이인지 알려 줘.",
    ),
    (
        "q300l",
        (4762,),
        3356,
        "ARCTIC Freezer 34 eSports DUO가 Cooler Master Q300L V2 기본 공랭 구성에 높이 기준으로 들어가? 두 높이와 남는 공간을 같이 알려 줘.",
    ),
    (
        "q300l",
        (4762,),
        3149,
        "Cooler Master Q300L V2 기본 공랭에 DeepCool AK620 기본형을 쓰면 높이가 몇 mm 남아 또는 넘어? 장착 한도도 같이 알려 줘.",
    ),
    (
        "q300l",
        (4762,),
        "15.9 cm",
        "쿨러를 재 보니 높이가 15.9 cm야. Cooler Master Q300L V2 기본 공랭에서 허용 높이와 비교해 몇 mm 차이고 높이상 맞는지 알려 줘.",
    ),
    (
        "q300l",
        (4762,),
        "158 mm",
        "Cooler Master Q300L V2에 넣을 쿨러 높이는 158이고 단위는 mm야. 기본 공랭 높이 한도와 여유를 몇 mm인지 적어 줘.",
    ),
    (
        "a1",
        (1979,),
        3149,
        "InWin A1 Prime에 DeepCool AK620 기본형을 넣을 거야. 두 높이 사양을 근거로 딱 맞는지 몇 mm 차이인지 알려 줘.",
    ),
    (
        "a1",
        (1979,),
        3383,
        "DeepCool AK620 DIGITAL을 InWin A1 Prime에 넣는다면 기본형과 혼동하지 말고, DIGITAL의 높이와 케이스 허용치 때문에 들어가는지 계산해 줘. 차이도 알려 줘.",
    ),
    (
        "a1",
        (1979,),
        "16.1 cm",
        "InWin A1 Prime 기본 구성에서 높이가 16.1 cm인 쿨러만 비교해 줘. 최대 높이는 몇 mm이고 내 쿨러는 얼마만큼 남거나 넘쳐?",
    ),
    (
        "a1",
        (2293,),
        "159 mm",
        "InWin A1 Plus 기본형에 설치할 쿨러의 높이 값은 159야. 단위는 밀리미터고, 케이스 상한과 높이 여유를 알려 줘.",
    ),
    (
        "epoch",
        (5510, 5513),
        "170 mm",
        "Fractal Design Epoch와 Fractal Design Epoch XL에 170 mm 높이 쿨러를 각각 달려고 해. 두 케이스의 기본 한도와 높이 여유를 따로 알려 줘.",
    ),
    (
        "epoch",
        (5513, 5510),
        "17.1 cm",
        "공랭 쿨러 높이는 17.1 cm야. Fractal Design Epoch XL, Fractal Design Epoch 순서로 높이만 보면 각각 몇 mm 남거나 초과하는지 허용치와 함께 알려 줘.",
    ),
    (
        "epoch",
        (5510, 5513),
        "17.61 cm",
        "17.61 cm 높이 쿨러를 Fractal Design Epoch나 Fractal Design Epoch XL 중 하나에 넣어야 해. 반올림으로 들어간다고 결론 내리지 말고 두 기본 사양에서 차이를 mm로 알려 줘.",
    ),
    (
        "epoch",
        (5510, 5513),
        3134,
        "Be quiet! Dark Rock Pro 5를 Fractal Design Epoch와 Fractal Design Epoch XL 중 어디에 달면 높이 여유가 얼마나 달라져? 두 케이스의 허용치와 여유를 각각 적어 줘.",
    ),
)

FAMILY = {
    1984: "InWin Chopin",
    2001: "InWin Chopin",
    1621: "Fractal Design Mood",
    4762: "Q300L",
    1979: "InWin A1",
    2293: "InWin A1",
    5510: "Fractal Design Epoch",
    5513: "Fractal Design Epoch",
    2101: "Pure Rock LP",
    2181: "IS-50X",
    2506: "Dark Rock TF",
    3356: "Freezer 34",
    3149: "DeepCool AK620",
    3383: "DeepCool AK620",
    3134: "Dark Rock Pro",
}


def evidence(db, id):
    title, revision, body = db.execute(
        "SELECT title,revision,body FROM evidence WHERE id=? AND locator='infobox'",
        (id,),
    ).fetchone()
    return {"id": id, "title": title, "revision": revision, "body": body}


def display_height(source, *, case):
    pattern = (
        r"^CPU 높이:[^\n]*?최대\s+(\d+(?:\.\d+)?)\s*mm"
        if case
        else r"^높이:\s*(\d+(?:\.\d+)?)\s*mm"
    )
    matches = re.findall(pattern, source["body"], flags=re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"expected a unique displayed height for {source['id']}")
    return Decimal(matches[0])


def make_cases(db):
    questions, labels = [], []
    for number, (group, case_ids, measurement, question) in enumerate(ROWS, 1):
        sources = [evidence(db, ref) for ref in case_ids]
        cooler = None
        if isinstance(measurement, int):
            cooler = evidence(db, measurement)
            actual = display_height(cooler, case=False)
            sources_with_cooler = sources + [cooler]
        else:
            value, unit = measurement.split()
            actual = Decimal(value) * (10 if unit == "cm" else 1)
            sources_with_cooler = sources
        checks = []
        for source in sources:
            limit = display_height(source, case=True)
            margin = limit - actual
            checks.append(
                {
                    "case_title": source["title"],
                    "case_evidence": source["id"],
                    "limit_mm": str(limit),
                    "actual_mm": str(actual),
                    "margin_mm": str(margin),
                    "fits_height": margin >= 0,
                }
            )
        questions.append({"id": number, "question": question})
        labels.append(
            {
                "id": number,
                "category": "case_cooler_height",
                "group": group,
                "input_kind": "named_cooler" if cooler else "user_measurement",
                "actual_input": cooler["title"] if cooler else measurement,
                "cooler_evidence": cooler["id"] if cooler else None,
                "family_title_fragments": sorted(
                    {FAMILY[row["id"]] for row in sources_with_cooler}
                ),
                "target_revisions": sorted(
                    {row["revision"] for row in sources_with_cooler}
                ),
                "support_groups": [[row["id"]] for row in sources_with_cooler],
                "checks": checks,
                "criteria": "높이 축만 평가. 각 케이스의 한도, 실제 높이, 부호가 맞는 차이와 장착 판정을 확인.",
            }
        )
    return questions, labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with sqlite3.connect(args.index.resolve().as_uri() + "?mode=ro", uri=True) as db:
        questions, labels = make_cases(db)
    for name, rows in (("questions", questions), ("gold", labels)):
        with (args.output / f"{name}.json").open("x", encoding="utf-8") as out:
            json.dump(rows, out, ensure_ascii=False, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
