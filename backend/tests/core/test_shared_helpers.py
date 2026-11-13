"""Contracts at shared helper boundaries, including read-only and transaction behavior."""

import json
import math
import sqlite3
from contextlib import closing

import pytest
from starlette.requests import Request

from app.core.errors import AppError, error_result
from app.core.hashing import canonical_json, digest, spaced_digest
from app.core.http import client_ip, client_ip_from, csrf_key, liveness, readiness_response
from app.core.jsonutil import clamp, loads
from app.core.titles import template_key, title_key
from app.storage import db, pipeline
from app.wikitext.infobox import find_template, infobox_params


def test_json_formats_keep_nan_unicode_and_whitespace_contracts():
    value = {"한글": float("nan"), "a": [1, None]}
    compact = canonical_json(value)
    assert compact == '{"a":[1,null],"한글":NaN}'
    assert math.isnan(json.loads(compact)["한글"])
    assert digest(value) != spaced_digest(value)


@pytest.mark.parametrize(
    "value,fallback,expected",
    [
        ("null", {}, {}),
        ("[]", {}, {}),
        ('{"a":1}', {}, {"a": 1}),
        (None, [], []),
        ("invalid", 0, 0),
        ("true", 0, True),
    ],
)
def test_json_reads_keep_typed_fallback_semantics(value, fallback, expected):
    assert loads(value, fallback) == expected


def test_bounds_and_title_keys_do_not_merge_distinct_normalizers():
    assert clamp(20, 1, 10) == 10 and clamp(0, 1, 10) == 1
    assert clamp(4, 10, 1) == 10
    assert title_key("  A__B  ") == "A  B"
    assert template_key(" Template:CPU_쿨러 ") == "cpu 쿨러"
    assert title_key("a") != title_key("A")


def test_infobox_matching_keeps_namespace_empty_and_top_level_rules():
    text = "{{Wrapper|x={{CPU|이름=중첩}}}}{{틀:CPU|이름= A |빈칸= |이름=B}}"
    assert str(find_template(text, "cpu").name) == "틀:CPU"
    assert infobox_params(text, "CPU") == {"이름": "B"}
    # A namespaced request names the same template page as the bare name.
    assert str(find_template(text, "틀:CPU").name) == "틀:CPU"
    assert infobox_params("{{CPU_쿨러|a=1}}", "CPU 쿨러") == {"a": "1"}


def test_domain_error_keeps_value_error_compatibility_and_existing_payload_shape():
    exc = AppError("invalid_document", "문서를 확인하세요.", 409, True, {"field": "model"})
    assert isinstance(exc, ValueError) and str(exc) == "문서를 확인하세요."
    assert (exc.code, exc.status, exc.retryable, exc.details) == (
        "invalid_document",
        409,
        True,
        {"field": "model"},
    )
    assert error_result(exc, outcome="needs_revision") == {
        "outcome": "needs_revision",
        "published": False,
        "error_code": "invalid_document",
    }


def test_readonly_variants_keep_timeouts_query_only_and_missing_file_behavior(
    tmp_path, monkeypatch
):
    target = tmp_path / "nested" / "data.sqlite3"
    monkeypatch.setattr(db.settings, "PLUGIN_DB_PATH", str(target))
    for reader in [db.read_connection, pipeline.read_connection]:
        with reader() as conn:
            assert conn is None
    assert not target.parent.exists()
    target.parent.mkdir()
    with closing(sqlite3.connect(target)) as conn:
        conn.execute("CREATE TABLE preserved(value)")
        conn.commit()
    for reader, timeout, query_only in [
        (db.read_connection, 5000, 0),
        (pipeline.read_connection, 10000, 1),
    ]:
        with reader() as conn:
            assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == timeout
            assert conn.execute("PRAGMA query_only").fetchone()[0] == query_only
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("INSERT INTO preserved VALUES (1)")
    with closing(sqlite3.connect(target)) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("preserved",)
        ]


@pytest.mark.parametrize("failure", [ValueError, KeyboardInterrupt])
def test_transaction_rolls_back_failed_writes_without_closing_connection(failure):
    with closing(db.open_sqlite(":memory:")) as conn:
        conn.execute("CREATE TABLE entries(value)")
        with db.transaction(conn):
            conn.execute("INSERT INTO entries VALUES (1)")
        with pytest.raises(failure):
            with db.transaction(conn):
                conn.execute("INSERT INTO entries VALUES (2)")
                raise failure()
        assert [row[0] for row in conn.execute("SELECT value FROM entries")] == [1]
        assert not conn.in_transaction


def test_begin_immediate_only_commits_pending_work_when_requested():
    with closing(db.open_sqlite(":memory:")) as conn:
        conn.execute("CREATE TABLE entries(value)")
        conn.execute("INSERT INTO entries VALUES (1)")
        with pytest.raises(sqlite3.OperationalError):
            db.begin_immediate(conn)
        assert conn.in_transaction
        db.begin_immediate(conn, commit_pending=True)
        conn.execute("INSERT INTO entries VALUES (2)")
        conn.rollback()
        assert [row[0] for row in conn.execute("SELECT value FROM entries")] == [1]


def test_http_helpers_preserve_ip_precedence_csrf_keys_and_health_status():
    request = Request(
        {"type": "http", "headers": [(b"x-real-ip", b" 203.0.113.1 ")], "client": ("127.0.0.1", 1)}
    )
    assert client_ip(request) == "203.0.113.1"
    assert client_ip(Request({"type": "http", "headers": [], "client": None})) == "unknown"
    assert csrf_key("login:csrf:web", "", "").split(":")[3:] == [
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    ]
    assert liveness() == {"alive": True}
    assert readiness_response({"ready": True}).status_code == 200
    assert readiness_response({"ready": False}).status_code == 503


def test_request_logging_preserves_empty_direct_host_while_rate_limits_use_unknown():
    from app.mcp_server.request_log import _client_ip

    assert client_ip_from("", "") == "unknown"
    assert _client_ip({"client": ("", 1)}, {}) == ""
    assert _client_ip({"client": ("127.0.0.1", 1)}, {"x-real-ip": " 203.0.113.2 "}) == "203.0.113.2"
