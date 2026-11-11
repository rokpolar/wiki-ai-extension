"""Run summaries read the existing request log."""

import json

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
