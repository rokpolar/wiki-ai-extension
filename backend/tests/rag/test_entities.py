import json
import sqlite3

import pytest

from sffwiki_rag.entities import resolve_products
from sffwiki_rag.query import product_evidence


def catalog(products, skus=()):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE catalog(revision,names)")
    db.execute("CREATE TABLE evidence(id,revision,locator,title,body)")
    db.execute("CREATE VIRTUAL TABLE search USING fts5(title,body)")
    for revision, names in products:
        db.execute("INSERT INTO catalog VALUES(?,?)", (revision, json.dumps(names)))
        db.execute(
            "INSERT INTO evidence VALUES(?,?,'infobox',?,?)",
            (revision, revision, names[0], "Source"),
        )
    for id, revision, sku in skus:
        db.execute(
            "INSERT INTO evidence VALUES(?,?,'sku/0','Memory family',?)",
            (id, revision, json.dumps({"sku": sku, "capacity_gb": 32})),
        )
    return db


def test_scoped_board_and_undashed_sku_keep_both_sources():
    db = catalog(
        [(1, ["Maker Board B840I"]), (2, ["Memory Family DDR5"])], [(20, 2, "AA32GX5M2B5200C38")]
    )
    trace = []
    rows = product_evidence(db, "Maker Board B840I에 aa32gx5m2b5200c38 장착?", trace=trace)
    assert {row["revision"] for row in rows} == {1, 2}
    assert trace[0]["sku_ids"] == [20]
    assert trace[0]["revisions"] == [1, 2]


def test_unique_short_model_and_long_gpu_are_independent():
    db = catalog([(1, ["Maker Q73"]), (2, ["GPU Maker Pulse 9200 XT"])])
    named, _ = resolve_products(db, "Q73에 GPU Maker Pulse 9200 XT를 넣으면?")
    assert named == {1, 2}
    assert resolve_products(db, "Q73X GPU Maker Pulse 9200 XT")[0] == {2}
    assert resolve_products(db, "AQ73 GPU Maker Pulse 9200 XT")[0] == {2}


def test_ambiguous_short_suffix_is_not_an_exact_product_identity():
    db = catalog([(1, ["Maker Q73"]), (2, ["Other Q73"])])
    trace = []
    assert resolve_products(db, "Q73의 공간", trace)[0] == set()
    assert trace[0]["ambiguous_mentions"][0]["revisions"] == [1, 2]
    assert resolve_products(db, "Maker Q73의 공간")[0] == {1}


def test_nested_model_is_suppressed_only_within_same_mention():
    db = catalog([(1, ["Maker Cooler X47"]), (2, ["Maker Cooler X47 FULL"])])
    assert resolve_products(db, "Maker Cooler X47 FULL의 높이")[0] == {2}
    assert resolve_products(db, "Maker Cooler X47과 Maker Cooler X47 FULL 비교")[0] == {1, 2}


@pytest.mark.parametrize("question", ["140mm 팬", "5600 XMP 32GB", "RGB5600XMP", "37 mm 높이"])
def test_measurements_and_partial_tokens_do_not_resolve_models(question):
    db = catalog([(1, ["Maker Fan 140mm"]), (2, ["Maker CPU 5600X"]), (3, ["Maker Cooler 37 mm"])])
    assert resolve_products(db, question)[0] == set()


def test_exact_sku_does_not_merge_punctuation_or_capacity_variants():
    db = catalog([(1, ["Memory Family"])], [(11, 1, "AA556C40BB-32"), (12, 1, "AA556C40BB-64")])
    assert resolve_products(db, "aa556c40bb-32")[1][0]["id"] == 11
    assert not resolve_products(db, "AA556C40BB32")[1]
    assert not resolve_products(db, "AA556C40BB-320")[1]


def test_explicit_revision_stays_scoped_after_multi_entity_resolution():
    db = catalog(
        [(1, ["Maker Board B840I"]), (2, ["Memory Family DDR5"])], [(20, 2, "AA32GX5M2B5200C38")]
    )
    rows = product_evidence(db, "Maker Board B840I AA32GX5M2B5200C38", revision=1)
    assert {row["revision"] for row in rows} == {1}


@pytest.mark.parametrize("token", ["Gen1", "Gen9", "DDR3", "16G", "48GB"])
def test_generation_and_capacity_labels_are_not_short_product_names(token):
    db = catalog([(1, [f"Maker Product {token}"])])
    assert resolve_products(db, f"{token} 규격의 제품")[0] == set()


@pytest.mark.parametrize("separator", ["/", "_"])
def test_exact_punctuated_sku_reserved_with_named_product(separator):
    prefix = f"XZ4200{separator}"
    db = catalog(
        [(1, ["Example Board BX41"]), (2, ["Storage Family"]), (3, ["Other Family"])],
        [(20, 2, prefix + "512G"), (21, 3, "XZ4200"), (22, 3, prefix + "1024G")],
    )
    trace = []
    rows = product_evidence(
        db, f"Example Board BX41에 ({prefix.lower()}512g)를 쓸 수 있어?", trace=trace
    )
    assert {row["revision"] for row in rows} == {1, 2}
    assert trace[0]["sku_ids"] == [20]
    assert resolve_products(db, f"{prefix}512GX")[1] == []
