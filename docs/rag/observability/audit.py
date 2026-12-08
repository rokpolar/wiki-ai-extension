import json
import sqlite3
from collections import Counter
from pathlib import Path

r = json.loads(Path(__file__).with_name("replay65.json").read_text())
root = Path(__file__).resolve().parents[3]
c = sqlite3.connect((root / "outputs/rag/index.sqlite").as_uri() + "?mode=ro", uri=True)
n = 0
for x in r:
    o = x.get("output")
    if not o:
        print(x)
        continue
    for e in o["evidence"]:
        assert c.execute(
            "select title,revision,locator,body from evidence where id=?", (e["id"],)
        ).fetchone() == tuple(e[k] for k in ["title", "revision", "locator", "text"])
        n += 1
    for step in o["trace"]:
        if step["action"] == "evaluate_constraints":
            for check in step["checks"]:
                assert check["margin"] == round(check["limit"] - check["actual"], 6)
                assert check["satisfied"] == (check["margin"] >= 0)
from uuid import UUID

seen = set()
for x in r:
    o = x["output"]
    UUID(o["request_id"])
    assert o["request_id"] not in seen
    seen.add(o["request_id"])
    calls = [t for t in o["trace"] if t["action"] == "model_call"]
    reported = [t for t in calls if t["usage_reported"]]
    m = o["metrics"]
    assert m["model_calls"] == len(calls) and m["usage_reported_calls"] == len(reported)
    assert m["usage_complete"] == (len(calls) == len(reported))
    for key in ["prompt_tokens", "completion_tokens", "total_tokens"]:
        expected = (
            sum(t["tokens"][key] for t in reported) if reported or not calls else None
        )
        assert m["tokens"][key] == expected
    for t in calls:
        assert not {"headers", "messages", "content", "prompt", "answer"} & set(t)
print(len(r), "responses", n, "evidence rows; request IDs and usage verified")
for group in ["holdout", "original", "extra", "boundaries", "units"]:
    print(group, Counter(x["output"]["status"] for x in r if x["set"] == group))
    for x in r:
        if x["set"] == group:
            print(x["id"], x["output"]["generation"], x["output"]["answer"][:500])
