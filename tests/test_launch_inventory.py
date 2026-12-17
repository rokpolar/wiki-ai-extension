"""Read-only launch inventory audit. Uses a temp SQLite file and a fake MediaWiki API."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "audit_launch_inventory.py"
FIXTURE_PATH = ROOT / "prototypes/build-studio/backend/tests/fixtures_dev_parts.py"


def load_audit():
    spec = importlib.util.spec_from_file_location("audit_launch_inventory", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_dev_parts():
    spec = importlib.util.spec_from_file_location("fixtures_dev_parts", FIXTURE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load_audit()


SEED = {
    "cases": [
        {
            "id": "lp-p8",
            "wikiTitle": "LAOPENG LP-P8",
            "wikiAliases": ["LP-P8"],
            "glbUrl": "/models/LP-P8.glb",
        }
    ],
    "parts": [
        {
            "id": "rog-b850i",
            "category": "mobo",
            "wikiTitle": "ASUS ROG STRIX B850-I GAMING WIFI",
            "wikiAliases": [],
            "glbUrl": "/models/B850-I.glb",
        },
        {
            "id": "cm-atmos-240",
            "category": "cooler",
            "wikiTitle": "Cooler Master MasterLiquid 240 Atmos",
            "wikiAliases": ["MasterLiquid 240 Atmos Black"],
            "glbUrl": "/models/Atmos240-Black-Block.glb",
            "radiatorGlbUrl": "/models/Atmos240-Black-Rad.glb",
        },
        {
            "id": "cm-atmos-240-white",
            "category": "cooler",
            "wikiTitle": "Cooler Master MasterLiquid 240 Atmos",
            "wikiAliases": ["Cooler Master MasterLiquid 240 Atmos White"],
            "glbUrl": "/models/Atmos240-White-Block.glb",
        },
        {
            "id": "matx-b850m",
            "category": "mobo",
            "wikiTitle": None,
            "glbUrl": "/models/MATX-B850M.glb",
            "isGeneric": True,
        },
    ],
    "adapters": [{"glbUrl": "/models/ATX-to-SFX-Bracket.glb", "mountInterface": "psu.atx.v1"}],
}

CATALOG_TS = """
export const HARDWARE_CATALOG: HardwareCatalogItem[] = [
  ...seedParts.filter(p => ['matx-b850m'].includes(p.id)).map(p => ({ ...p })),
  {
    id: 'rog-b850i',
    category: 'mobo',
    glbUrl: '/models/B850-I.glb',
  },
  {
    id: 'cm-atmos-240-white',
    category: 'cooler',
    wikiTitle: 'Cooler Master MasterLiquid 240 Atmos White',
  },
  {
    id: 'sf850',
    category: 'psu',
  },
];
"""


def write_fixture_tree(tmp_path: Path) -> dict[str, Path]:
    seed_path = tmp_path / "seed.json"
    seed_path.write_text(json.dumps(SEED), encoding="utf-8")
    catalog_path = tmp_path / "hardwareCatalog.ts"
    catalog_path.write_text(CATALOG_TS, encoding="utf-8")
    db_path = tmp_path / "studio.db"
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE studio_builds (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE TABLE studio_model_submissions (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            title_norm TEXT NOT NULL,
            category TEXT NOT NULL,
            search TEXT NOT NULL,
            reviewed TEXT,
            payload TEXT NOT NULL
        );
        """
    )
    builds = [
        (
            "build-retired",
            json.dumps(
                {
                    "caseId": "lp-p8",
                    "selection": {"psu": "sf850", "fan_top": "nf-a12x25-black", "fan_rear": None},
                }
            ),
        ),
        (
            "build-rear",
            json.dumps({"caseId": "lp-p8", "selection": {"fan_rear": "dual-nf-a9x25"}}),
        ),
        (
            "build-finish",
            json.dumps(
                {
                    "caseId": "lp-p8",
                    "selection": {"mobo": "rog-b850i"},
                    "partFinishes": {"sf750-silver": "obsidian"},
                }
            ),
        ),
        (
            "build-clean",
            json.dumps({"caseId": "lp-p8", "selection": {"mobo": "rog-b850i", "cooler": "cm-atmos-240"}}),
        ),
        ("build-bad", "{"),
    ]
    connection.executemany("INSERT INTO studio_builds VALUES (?, '2026-12-16T00:00:00Z', ?)", builds)

    def submission(status: str, part_id: str | None, title: str, published: str | None) -> str:
        return json.dumps(
            {
                "id": f"sub-{status}",
                "status": status,
                "partId": part_id,
                "wikiTitle": title,
                "wikiUrl": f"https://wiki.example/index.php/{title.replace(' ', '_')}" if title else "",
                "publishedGlbUrl": published,
                "fileName": "card.glb",
                "sha256": "abc123",
                "category": "gpu",
            }
        )

    rows = [
        (
            "sub-pending",
            "pending",
            submission("pending", "sf850", "Old Parametric Card", "https://models.sffwiki.org/pending.glb"),
        ),
        (
            "sub-approved",
            "approved",
            submission("approved", "rog-b850i", "ASUS ROG STRIX B850-I GAMING WIFI", None),
        ),
        (
            "sub-rejected",
            "rejected",
            submission("rejected", "sf850", "Rejected Card", None),
        ),
    ]
    connection.executemany(
        "INSERT INTO studio_model_submissions VALUES (?, ?, 'abc', 't', 'gpu', 's', NULL, ?)",
        rows,
    )
    connection.commit()
    connection.close()

    submissions = tmp_path / "submissions"
    (submissions / "pending").mkdir(parents=True)
    (submissions / "approved").mkdir()
    (submissions / "pending" / "sub-pending.glb").write_bytes(b"glb-pending")
    (submissions / "pending" / "orphan.glb").write_bytes(b"glb-orphan")
    (submissions / "approved" / "sub-approved_abc123def456.glb").write_bytes(b"glb-approved")
    return {"seed": seed_path, "catalog": catalog_path, "db": db_path, "submissions": submissions}


def fake_wiki(api_url: str, params: dict[str, str]) -> dict:
    assert api_url.startswith("https://")
    assert params["action"] == "query"
    assert params["format"] == "json"
    if params.get("list") == "allpages":
        assert params["apnamespace"] == "0"
        if "apcontinue" not in params:
            return {
                "continue": {"apcontinue": "Old", "continue": "-||"},
                "query": {
                    "allpages": [
                        {"pageid": 1, "ns": 0, "title": "LAOPENG LP-P8"},
                        {"pageid": 2, "ns": 0, "title": "대문"},
                    ]
                },
            }
        return {
            "query": {
                "allpages": [
                    {"pageid": 3, "ns": 0, "title": "Old Product"},
                    {"pageid": 4, "ns": 0, "title": "LP-P8"},
                    {"pageid": 5, "ns": 0, "title": "안내"},
                ]
            }
        }
    assert params.get("prop") == "info"
    pages = {
        "1": {"pageid": 1, "title": "LAOPENG LP-P8", "lastrevid": 11},
        "2": {"pageid": 2, "title": "대문", "lastrevid": 2},
        "3": {"pageid": 3, "title": "Old Product", "lastrevid": 30},
        "4": {"pageid": 4, "title": "LP-P8", "lastrevid": 4, "redirect": ""},
        "5": {"pageid": 5, "title": "안내", "lastrevid": 5},
    }
    wanted = set(params["pageids"].split("|"))
    return {"query": {"pages": {key: value for key, value in pages.items() if key in wanted}}}


def test_retired_ids_match_backend_fixture():
    parts = load_dev_parts().DEV_PARTS
    assert [part["id"] for part in parts] == list(audit.RETIRED_PART_IDS)
    assert len(audit.RETIRED_PART_IDS) == 16


def test_saved_builds_and_submissions(tmp_path: Path):
    paths = write_fixture_tree(tmp_path)
    before = paths["db"].read_bytes()
    report = audit.run_audit(
        seed_path=paths["seed"],
        catalog_path=paths["catalog"],
        db_path=paths["db"],
        submissions_dir=paths["submissions"],
        rag_dir=None,
    )
    assert paths["db"].read_bytes() == before

    builds = report["saved_builds"]
    assert builds["table_present"] is True
    assert builds["total_builds"] == 5
    assert builds["parse_errors"] == 1
    assert builds["affected_builds"] == 3
    assert builds["by_id"]["sf850"] == {"buildCount": 1, "buildIds": ["build-retired"]}
    assert builds["by_id"]["nf-a12x25-black"]["buildCount"] == 1
    assert builds["by_id"]["dual-nf-a9x25"]["buildIds"] == ["build-rear"]
    assert builds["by_id"]["sf750-silver"]["buildIds"] == ["build-finish"]
    assert builds["by_id"]["asrock-b850i"]["buildCount"] == 0

    submissions = report["submissions"]
    assert submissions["status_counts"]["rejected"] == 1
    assert submissions["pending_count"] == 1
    assert submissions["approved_count"] == 1
    assert submissions["active_count"] == 2
    pending = next(item for item in submissions["items"] if item["status"] == "pending")
    approved = next(item for item in submissions["items"] if item["status"] == "approved")
    assert pending["retiredPart"] is True
    assert pending["r2Linked"] is True
    assert pending["publishedGlbUrl"].startswith("https://models.sffwiki.org/")
    assert pending["wikiTitle"] == "Old Parametric Card"
    assert "pending/sub-pending.glb" in pending["localFiles"]
    assert pending["isolationCandidate"] is True
    assert approved["canonicalTitleMatch"] is True
    assert approved["isolationCandidate"] is False
    assert any(name.startswith("approved/sub-approved_") for name in approved["localFiles"])
    assert submissions["orphan_glb_files"] == ["pending/orphan.glb"]

    diff = report["catalog_diff"]
    assert diff["ids_only_in_seed"] == ["cm-atmos-240"]
    assert diff["ids_only_in_catalog"] == ["sf850"]
    assert diff["wiki_title_missing_in_catalog"] == [
        {"id": "rog-b850i", "seedWikiTitle": "ASUS ROG STRIX B850-I GAMING WIFI"}
    ]
    assert diff["wiki_title_mismatch"] == [
        {
            "id": "cm-atmos-240-white",
            "seedWikiTitle": "Cooler Master MasterLiquid 240 Atmos",
            "catalogWikiTitle": "Cooler Master MasterLiquid 240 Atmos White",
        }
    ]
    assert diff["mismatch_count"] == 4
    assert report["canonical"]["document_count"] == 3
    assert report["canonical"]["sku_count"] == 4
    atmos = next(doc for doc in report["canonical"]["documents"] if "Atmos" in doc["canonicalTitle"])
    assert atmos["primaryPartId"] == "cm-atmos-240"
    assert atmos["variantPartIds"] == ["cm-atmos-240-white"]
    assert "/models/Atmos240-Black-Rad.glb" in atmos["glbFiles"]
    assert [item["id"] for item in report["generic_glb"]] == ["matx-b850m"]


def test_missing_builds_table_is_empty(tmp_path: Path):
    paths = write_fixture_tree(tmp_path)
    connection = sqlite3.connect(paths["db"])
    connection.execute("DROP TABLE studio_builds")
    connection.commit()
    connection.close()
    report = audit.run_audit(
        seed_path=paths["seed"],
        catalog_path=paths["catalog"],
        db_path=paths["db"],
        submissions_dir=paths["submissions"],
        rag_dir=None,
    )
    assert report["saved_builds"]["table_present"] is False
    assert report["saved_builds"]["total_builds"] == 0
    assert report["saved_builds"]["affected_builds"] == 0


def test_readonly_connection_rejects_writes(tmp_path: Path):
    db_path = tmp_path / "ro.db"
    sqlite3.connect(db_path).execute("CREATE TABLE t(x)").connection.commit()
    # The statement above may not keep the schema if connection closes early.
    connection = sqlite3.connect(db_path)
    connection.execute("CREATE TABLE IF NOT EXISTS t(x)")
    connection.commit()
    connection.close()
    readonly = audit.connect_readonly(db_path)
    with pytest.raises(sqlite3.OperationalError):
        readonly.execute("INSERT INTO t VALUES (1)")
    readonly.close()


def test_mediawiki_classification(tmp_path: Path):
    paths = write_fixture_tree(tmp_path)
    report = audit.run_audit(
        seed_path=paths["seed"],
        catalog_path=paths["catalog"],
        db_path=paths["db"],
        submissions_dir=paths["submissions"],
        rag_dir=None,
        mediawiki_api="https://wiki.example/api.php",
        fetch_json=fake_wiki,
    )
    wiki = report["mediawiki"]
    assert wiki["queried"] is True
    assert wiki["page_count"] == 5
    assert wiki["core_match_count"] == 1
    matched = wiki["core_matches"][0]
    assert matched["title"] == "LAOPENG LP-P8"
    assert matched["pageid"] == 1
    assert matched["revid"] == 11
    assert matched["is_redirect"] is False
    assert [page["title"] for page in wiki["alias_pages"]] == ["LP-P8"]
    assert wiki["alias_pages"][0]["is_redirect"] is True
    assert wiki["alias_pages"][0]["revid"] == 4
    assert {page["title"] for page in wiki["preserve_meta"]} == {"대문", "안내"}
    assert [page["title"] for page in wiki["delete_candidates"]] == ["Old Product"]
    assert wiki["delete_candidates"][0]["pageid"] == 3
    assert wiki["delete_candidates"][0]["revid"] == 30
    assert "ASUS ROG STRIX B850-I GAMING WIFI" in wiki["missing_canonical_titles"]
    assert "LAOPENG LP-P8" not in wiki["missing_canonical_titles"]


def test_cli_writes_json_and_markdown(tmp_path: Path):
    paths = write_fixture_tree(tmp_path)
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = audit.main(
        [
            "--db",
            str(paths["db"]),
            "--seed",
            str(paths["seed"]),
            "--catalog",
            str(paths["catalog"]),
            "--submissions-dir",
            str(paths["submissions"]),
            "--no-rag",
            "--output-json",
            str(out_json),
            "--output-md",
            str(out_md),
        ]
    )
    assert code == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["read_only"] is True
    assert payload["saved_builds"]["affected_builds"] == 3
    assert payload["mediawiki"]["queried"] is False
    markdown = out_md.read_text(encoding="utf-8")
    assert "sf850" in markdown
    assert "오프라인" in markdown


def test_repository_seed_contract():
    report = audit.run_audit(rag_dir=None, db_path=ROOT / "missing-studio.db", submissions_dir=ROOT / "missing-submissions")
    assert report["canonical"]["document_count"] == 49
    assert report["canonical"]["case_count"] == 13
    assert report["canonical"]["sku_count"] == 51
    assert [item["id"] for item in report["generic_glb"]] == list(audit.GENERIC_GLB_IDS)
    assert all(item["wikiTitle"] in (None, "") for item in report["generic_glb"])
    assert report["catalog_diff"]["mismatch_count"] == 0
    assert report["catalog_diff"]["mode"] == "full-seed-parts"
    color_docs = [doc for doc in report["canonical"]["documents"] if doc["variantPartIds"]]
    assert {(doc["primaryPartId"], tuple(doc["variantPartIds"])) for doc in color_docs} == {
        ("tcreate-expert-black", ("tcreate-expert-white",)),
        ("cm-atmos-240", ("cm-atmos-240-white",)),
    }
    assert report["saved_builds"]["table_present"] is False
    assert report["database"]["present"] is False
