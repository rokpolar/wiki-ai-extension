import json
import time
from datetime import UTC, datetime

import requests
from fastapi.testclient import TestClient
from test_generations import checkpoint, page

from sffwiki_rag.generations import GenerationStore
from sffwiki_rag.main import create_app
from sffwiki_rag.wiki_source import WikiSource


def test_reconcile_mediawiki_responses_and_serve_current_generation(tmp_path, monkeypatch):
    records = {1: page(1, 100, "Wizard Chassis", 60), 2: page(2, 101, "Boreal Tower", 90)}
    hidden = set()
    body_batches = []

    class WikiAPI:
        headers = {}

        def get(self, url, *, params, auth, **kwargs):
            request = requests.Request("GET", url, params=params, auth=auth).prepare()
            assert "Authorization" not in request.headers
            response = requests.Response()
            response.status_code = 200
            response._content = json.dumps(self.result(params)).encode()
            return response

        def close(self):
            pass

        @staticmethod
        def result(query):
            envelope = {"curtimestamp": datetime.now(UTC).isoformat(), "batchcomplete": True}
            if "pageids" in query:
                ids = [int(id) for id in query["pageids"].split("|")]
                body_batches.append(ids)
                content = True
            else:
                ids = sorted(records)
                content = False
                if len(ids) > 1 and "gapcontinue" not in query:
                    envelope["continue"] = {"gapcontinue": str(ids[-1])}
                    ids = ids[:-1]
                elif "gapcontinue" in query:
                    ids = [int(query["gapcontinue"])]
            result = []
            for id in ids:
                if id not in records:
                    result.append({"pageid": id, "missing": True})
                    continue
                item = records[id]
                rev = item["revisions"][0]
                if id in hidden:
                    revision = {"revid": rev["revid"], "sha1hidden": True, "texthidden": True}
                else:
                    revision = dict(rev)
                    if not content:
                        revision.pop("slots")
                result.append({**item, "lastrevid": rev["revid"], "revisions": [revision]})
            return {**envelope, "query": {"pages": result}}

    source = WikiSource("https://wiki.invalid/api.php", session=WikiAPI())
    store = GenerationStore(tmp_path / "managed")
    monkeypatch.setenv("RAG_STORE", str(store.root))
    monkeypatch.setenv("RAG_RETRIEVAL_MODE", "lexical")
    for name in ("OPENAI_API_KEY", "RAG_OPENAI_CREDENTIALS_FILE", "RAG_LLM_URL", "RAG_LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)

    try:
        first = store.sync(source)
        with TestClient(create_app()) as client:

            def ask(title):
                result = client.post(
                    "/v1/queries",
                    json={
                        "question": title,
                        "mode": "documents",
                        "product": title,
                    },
                )
                assert result.status_code == 200
                assert result.headers["Cache-Control"] == "no-store"
                return result.json()

            original = ask("Wizard Chassis")
            assert original["source"]["generation"] == first["generation"]
            assert {(item["pageid"], item["revision"]) for item in original["evidence"]} == {
                (1, 100)
            }
            same = store.sync(source)
            assert not same["built"] and same["fetched_pages"] == 0

            records[1] = page(1, 200, "Wizard Chassis Mark II", 67)
            changed = store.sync(source)
            updated = ask("Wizard Chassis Mark II")
            assert changed["fetched_pages"] == 1
            assert {(item["pageid"], item["revision"]) for item in updated["evidence"]} == {
                (1, 200)
            }
            assert any("67 mm" in item["text"] for item in updated["evidence"])

            hidden.add(1)
            store.sync(source)
            after_hide = checkpoint(store)
            store.sync(source)
            assert checkpoint(store)["epoch"] == after_hide["epoch"]
            store.rollback(first["generation"])
            assert not ask("Wizard Chassis")["evidence"]
            assert ask("Boreal Tower")["evidence"][0]["pageid"] == 2

            del records[2]
            store.sync(source)
            store.rollback(first["generation"])
            assert not ask("Boreal Tower")["evidence"]
            assert body_batches == [[1, 2], [1], [1], [1], [1, 2]]

            with store.writer() as db:
                db.execute(
                    "UPDATE meta SET value=? WHERE key='verified_at'", (str(time.time() - 400),)
                )
            assert client.get("/health").json()["code"] == "source_stale"
            stale = client.post("/v1/queries", json={"question": "Boreal Tower"})
            assert stale.status_code == 503 and stale.json()["code"] == "source_stale"
    finally:
        source.close()
