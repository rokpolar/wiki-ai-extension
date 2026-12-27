"""Run summaries read the existing request log."""

import json

import pytest

from app.cli import request_report as report


def _call(ts, tool, ms=100, arguments=None, result=None, status=200):
    return {
        "ts": f"2026-11-05T00:{ts}.000+00:00",
        "method": "POST",
        "status": status,
        "ms": ms,
        "request": {
            "body": {
                "json": {
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": arguments or {}},
                }
            }
        },
        "response": {"body": {"json": {"result": json.dumps(result or {})}}},
    }


def _log(tmp_path, rows):
    path = tmp_path / "requests.jsonl"
    text = "\n".join(json.dumps(row) for row in rows) + "\nnot json\n"
    path.write_text(text, encoding="utf-8")
    return path


def test_run_summary_follows_the_preparation_and_reports_failures_and_gaps(tmp_path):
    path = _log(
        tmp_path,
        [
            {"ts": "2026-11-05T00:00:00.000+00:00", "method": "GET", "status": 200},
            _call(
                "01:00",
                "prepare_document",
                arguments={"run_key": "other"},
                result={"preparation_id": "doc_other"},
            ),
            _call(
                "02:00",
                "prepare_document",
                arguments={"run_key": "wanted"},
                result={"outcome": "needs_revision", "error_code": "main_namespace_target"},
            ),
            _call(
                "02:10",
                "prepare_document",
                arguments={"run_key": "wanted"},
                result={"preparation_id": "doc_wanted"},
            ),
            _call("05:10", "submit_document", ms=1500, arguments={"preparation_id": "doc_wanted"}),
            _call("05:11", "submit_document", arguments={"preparation_id": "doc_other"}),
        ],
    )
    summary = report.summarize(report.for_run(report.read_calls(path), "wanted"))
    assert summary["calls"] == 3
    assert summary["wall_seconds"] == 190
    assert summary["tools"]["submit_document"] == {"calls": 1, "server_ms": 1500}
    assert summary["failures"][0]["error_code"] == "main_namespace_target"
    assert summary["gaps"] == [
        {"after": "prepare_document", "before": "submit_document", "seconds": 180}
    ]


def test_null_error_code_is_not_a_failure(tmp_path):
    path = _log(
        tmp_path, [_call("01:00", "acquire_representative_image", result={"error_code": None})]
    )
    assert report.summarize(report.read_calls(path))["failures"] == []


def test_time_window_limits_calls(tmp_path):
    path = _log(tmp_path, [_call("01:00", "get_profile"), _call("09:00", "get_wiki_page")])
    calls = report.read_calls(path, "2026-11-05T00:05", "2026-11-05T00:10")
    assert [call["tool"] for call in calls] == ["get_wiki_page"]


def test_empty_selection_is_reported():
    assert report.summarize([]) == {"calls": 0}


def test_summary_counts_retries_codes_revisions_and_follow_up():
    calls = [
        dict(
            ts="2026-11-05T00:01:00+00:00",
            tool="prepare_document",
            arguments={"run_key": "r"},
            ms=1,
            status=200,
            response="{}",
            error_code="wiki_revision_conflict",
        ),
        dict(
            ts="2026-11-05T00:01:01+00:00",
            tool="prepare_document",
            arguments={"run_key": "r"},
            ms=1,
            status=200,
            response="{}",
        ),
    ]
    summary = report.summarize(calls)
    assert summary["retries"] == 1
    assert summary["failure_codes"] == {"wiki_revision_conflict": 1}
    assert summary["workers"] == ["unknown"]
    assert summary["revisions"] == []
    assert "prepare_document" in summary["follow_up"][0]
    published = dict(
        calls[1],
        tool="submit_document",
        arguments={},
        response='{"revision_id": 723}',
        ts="2026-11-05T00:01:02+00:00",
    )
    summary = report.summarize([*calls, published])
    assert summary["revisions"] == [723]
    assert summary["follow_up"] == []


def test_worker_comes_from_the_log_and_never_fails_without_it(tmp_path):
    row = _call("01:00", "get_profile")
    row["client_id"] = "chatgpt"
    calls = report.read_calls(_log(tmp_path, [row, _call("02:00", "get_profile")]))
    assert report.summarize(calls)["workers"] == ["chatgpt", "unknown"]


def test_historical_product_submission_still_counts_its_confirmed_revision(tmp_path):
    path = _log(
        tmp_path,
        [
            _call(
                "01:00",
                "prepare_product",
                arguments={"run_key": "historical"},
                result={"preparation_id": "old-preparation"},
            ),
            _call(
                "02:00",
                "submit_product",
                arguments={"preparation_id": "old-preparation"},
                result={"published": True, "revision_id": 123},
            ),
        ],
    )
    summary = report.summarize(report.for_run(report.read_calls(path), "historical"))
    assert summary["calls"] == 2
    assert summary["revisions"] == [123]
    assert summary["follow_up"] == []


# V2 tools.


def _v2(ts, tool, data, *, arguments=None, actor="alice", ms=100, sse=True, status=200, limit=None):
    """A record as the request log writes it: SSE text, notes and optional truncation."""
    row = _call(ts, tool, ms=ms, arguments=arguments, status=status)
    row["request"]["body"]["json"]["id"] = 7
    if actor:
        row["notes"] = [{"event": "access_token", "result": "ok", "subject": actor}]
    result = data
    if "content" not in data and "isError" not in data:
        text = json.dumps(data, ensure_ascii=False, indent=2)
        result = {"content": [{"type": "text", "text": text}], "structuredContent": data}
    message = {"jsonrpc": "2.0", "id": 7, "result": result}
    if not sse:
        row["response"] = {"body": {"json": message}}
        return row
    progress = json.dumps({"jsonrpc": "2.0", "method": "notifications/progress", "params": {}})
    text = f"data: {progress}\r\n\r\nevent: message\r\ndata: {json.dumps(message)}\r\n\r\n"
    row["response"] = {"body": {"text": text[:limit], **({"truncated": True} if limit else {})}}
    return row


def _outcome(tmp_path, tool, data, **kwargs):
    calls = report.read_calls(_log(tmp_path, [_v2("01:00", tool, data, **kwargs)]))
    (entry,) = report.summarize(calls)["v2"]["tools"].values()
    return next(name for name in entry if name not in {"calls", "duration_ms"})


@pytest.mark.parametrize("sse", [False, True])
@pytest.mark.parametrize(
    ("tool", "data", "expected"),
    [
        ("save_wiki_page", {"saved": True, "revision_id": 5}, "success"),
        ("save_wiki_page", {"saved": False, "error_code": "edit_conflict"}, "failed"),
        ("save_wiki_page", {"saved": False, "error_code": "outcome_unknown"}, "unknown"),
        ("save_wiki_page", {"saved": False, "ok": True, "dry_run": True}, "dry_run"),
        ("submit_review", {"saved": True, "photos": [{"status": "uploaded"}]}, "success"),
        ("submit_review", {"saved": True, "photos": [{"status": "failed"}]}, "partial"),
        ("submit_review", {"saved": True, "review_list": {"status": "failed"}}, "partial"),
        ("submit_review", {"saved": "unknown", "error_code": "save_outcome_unknown"}, "unknown"),
        ("move_wiki_page", {"dry_run": False, "moved": True, "verified": True}, "success"),
        ("move_wiki_page", {"dry_run": True, "moved": False, "status": "ready"}, "dry_run"),
        (
            "move_wiki_page",
            {"dry_run": False, "moved": None, "error_code": "move_outcome_unknown"},
            "unknown",
        ),
        ("delete_wiki_page", {"dry_run": False, "deleted": True, "verified": True}, "success"),
        (
            "delete_wiki_page",
            {
                "dry_run": False,
                "deleted": True,
                "verified": True,
                "file_deletions": [{"deleted": True}, {"deleted": None}],
            },
            "partial",
        ),
        ("upload_wiki_image", {"status": "verified", "failed_count": 0}, "success"),
        ("upload_wiki_image", {"status": "verified", "failed_count": 2}, "partial"),
        ("upload_wiki_image", {"status": "failed", "error_code": "invalid_image"}, "failed"),
        ("generate_3d_model", {"job_id": "j", "status": "ready"}, "success"),
        ("generate_3d_model", {"status": "ready", "publish_blocked": True}, "partial"),
        ("generate_3d_model", {"job_id": "j", "status": "queued"}, "pending"),
        ("generate_3d_model", {"error": "studio_request_failed", "status": 422}, "failed"),
        ("register_3d_model", {"id": "s", "status": "approved"}, "success"),
        ("register_3d_model", {"id": "s", "status": "pending"}, "pending"),
        ("delete_3d_model", {"dry_run": False, "deleted": True}, "success"),
        ("delete_3d_model", {"dry_run": True, "deleted": False}, "dry_run"),
        ("delete_3d_model", {"error": "studio_request_failed", "dry_run": False}, "failed"),
        ("delete_3d_model", {"error": "studio_outcome_unknown", "dry_run": False}, "unknown"),
        ("set_case_finishes", {"updated": True, "part_id": "hyte-y70"}, "success"),
        ("set_case_finishes", {"updated": False, "error": "studio_request_failed"}, "failed"),
        ("set_case_finishes", {"updated": None, "error": "studio_outcome_unknown"}, "unknown"),
        ("create_model_upload_session", {"sessionId": "s"}, "success"),
        ("create_model_upload_session", {"error": "approval_pending"}, "failed"),
        ("get_3d_render_job", {"job_id": "j", "status": "failed"}, "failed"),
        ("save_wiki_page", {"isError": True, "content": []}, "failed"),
    ],
)
def test_v2_outcomes(tmp_path, tool, data, expected, sse):
    assert _outcome(tmp_path, tool, data, sse=sse) == expected


def test_v2_result_is_read_when_the_body_was_cut_off(tmp_path):
    # The text block is whole and only the inspection image after it is cut.
    image = [
        {"type": "text", "text": json.dumps({"job_id": "j", "status": "ready"})},
        {"type": "image", "data": "A" * 5000},
    ]
    assert _outcome(tmp_path, "generate_3d_model", {"content": image}, limit=1000) == "success"
    # The text block itself is cut: leading flags still decide the outcome.
    saved = {"saved": True, "revision_id": 9, "page_title": "P", "warnings": ["w" * 5000]}
    assert _outcome(tmp_path, "save_wiki_page", saved, limit=1000) == "success"
    # Cut before any field: the log cannot tell, so neither success nor failure is claimed.
    assert _outcome(tmp_path, "save_wiki_page", saved, limit=120) == "unknown"


def test_v2_summary_groups_by_tool_account_and_page(tmp_path):
    page = {"page_title": "Case A"}
    path = _log(
        tmp_path,
        [
            _v2("01:00", "save_wiki_page", {"saved": True, "revision_id": 11}, arguments=page),
            _v2(
                "01:10",
                "save_wiki_page",
                {"saved": False, "error_code": "edit_conflict"},
                arguments=page,
                ms=300,
                actor="bob",
            ),
            _v2("01:20", "save_wiki_page", {}, arguments=page, ms=800, status=500, actor=None),
            _v2(
                "01:30", "create_model_upload_session", {"sessionId": "s"}, arguments={"title": "B"}
            ),
            _v2("01:40", "search_wiki", {"pages": []}),
        ],
    )
    summary = report.summarize(report.read_calls(path))
    v2 = summary["v2"]
    assert v2["tools"]["save_wiki_page"] == {
        "calls": 3,
        "success": 1,
        "failed": 2,
        "duration_ms": {"total": 1200, "median": 300, "max": 800},
    }
    assert v2["actors"] == {
        "alice": {"calls": 2, "success": 2},
        "bob": {"calls": 1, "failed": 1},
        "unknown": {"calls": 1, "failed": 1},
    }
    assert v2["subjects"]["Case A"] == {"calls": 3, "success": 1, "failed": 2}
    assert v2["error_codes"] == {"edit_conflict": 1, "http_500": 1}
    assert v2["revisions"] == [11]
    assert [row["actor"] for row in v2["incomplete"]] == ["bob", "unknown"]
    # Legacy metrics keep their meaning; V2 revisions are listed separately.
    assert summary["calls"] == 5
    assert summary["revisions"] == []
    assert summary["follow_up"] == []
    assert summary["workers"] == ["alice", "bob", "unknown"]


def test_logs_without_v2_calls_have_no_v2_section(tmp_path):
    summary = report.summarize(report.read_calls(_log(tmp_path, [_call("01:00", "get_profile")])))
    assert "v2" not in summary


def test_v2_calls_with_requests_over_the_log_limit_are_still_counted(tmp_path):
    article = '{"name": "x", "page_title": "in the text"} ' * 500
    rows = []
    for ts, title in (("01:00", 'Case "A"'), ("01:10", "Case B")):
        row = _v2(ts, "save_wiki_page", {"saved": True, "revision_id": 5})
        payload = {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "save_wiki_page",
                "arguments": {"page_title": title, "wikitext": article},
            },
        }
        row["request"]["body"] = {"truncated": True, "text": json.dumps(payload)[:2000]}
        rows.append(row)
    legacy = _call("02:00", "submit_document")
    legacy["request"]["body"] = {
        "truncated": True,
        "text": '{"method": "tools/call", "params": {"name": "submit_document"',
    }
    summary = report.summarize(report.read_calls(_log(tmp_path, [*rows, legacy])))
    assert summary["calls"] == 2
    assert summary["retries"] == 0
    assert set(summary["v2"]["subjects"]) == {'Case "A"', "Case B"}
    assert summary["v2"]["tools"]["save_wiki_page"]["success"] == 2
