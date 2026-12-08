import json
import sqlite3
from contextlib import closing

from sffwiki_rag.collections_search import matches_fan, matches_ssd
from sffwiki_rag.measurements import measurements


def test_filter_joins_capacity_to_its_own_write_column():
    def row(id, cells):
        return {"id": id, "locator": f"table/0/{id}", "body": json.dumps(cells)}

    rows = [
        row(1, {"용량 (GB)": "1000", "순차 읽기 (MB/s)": "7000", "순차 쓰기 (MB/s)": "4000"}),
        row(
            2,
            {
                "용량 (GB)": "2,000",
                "순차 읽기 (MB/s)": "7200",
                "순차 쓰기 (MB/s)": "6200",
                "쓰기 내구성 (TBW)": "1200",
            },
        ),
    ]
    assert [(speed, [r["id"] for r in refs]) for speed, _, refs in matches_ssd(rows, 2000)] == [
        (-6200, [2])
    ]
    assert not matches_ssd(rows, 500)


def test_fan_size_alone_and_comparison_do_not_prove_fit():
    info = {"id": 1, "locator": "infobox", "body": "팬 크기: 120 mm"}

    def sec(text):
        return {"id": 2, "locator": "section/0", "body": text}

    assert not matches_fan([info], 120, 25)
    assert not matches_fan([info, sec("일반적인 25 mm 두께 팬보다 두껍다.")], 120, 25)
    assert not matches_fan([info, sec("본체 120 × 120 × 28 mm")], 120, 25)
    assert matches_fan([info, sec("팬 자체의 두께는 25 mm이다.")], 120, 25)


def test_gpu_thickness_never_uses_cpu_height():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE catalog(revision INTEGER,category TEXT,names TEXT,facts TEXT)")
        cfg = {
            "name": "기본",
            "condition": "배플 포함",
            "cpu_cooler_max_height": {"value": 58, "unit": "mm"},
        }
        db.execute(
            "INSERT INTO catalog VALUES(1,'case',?,?)",
            (json.dumps(["Example Box"]), json.dumps({"configurations": [cfg]})),
        )
        row = {
            "id": 9,
            "revision": 1,
            "locator": "infobox",
            "title": "Example Box",
            "body": "CPU 높이: 58 mm",
        }

        def run():
            return measurements(
                db,
                "Example Box가 3슬롯이면 두께가 59 mm인 카드가 들어가?",
                [row],
                [],
                lambda *args: args,
            )

        assert run()[0] == "partial" and "미확정" in run()[1]
        cfg["gpu_max_thickness"] = {"value": 60, "unit": "mm"}
        db.execute("UPDATE catalog SET facts=?", (json.dumps({"configurations": [cfg]}),))
        assert run()[0] == "answered" and "= 1 mm" in run()[1]
