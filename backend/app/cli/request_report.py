"""Summarize MCP tool calls from the plugin request log. Read-only; nothing leaves the log file.

python -m app.cli.request_report --run-key RUN_KEY
python -m app.cli.request_report --since 2026-11-05T00:47 --until 2026-11-05T00:59
"""

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

from app.core.config import settings

_GAP_SEC = 60
_PREPARATION_ID = re.compile(r"preparation_id\W+([A-Za-z0-9_-]+)")
_FIELD = r"{}\W+([a-z_]+)"
_REVISION = re.compile(r"revision_id\W+([1-9][0-9]*)")
# Historical logs contain retired submissions whose confirmed revisions must still count.
# This allow-list is log parsing only; it never advertises callable tools.
# submit_product is retired but still appears in logs older than 0.20.0, whose
# published revisions this report must keep counting.
_SETTLED_TOOLS = {"submit_document", "get_document_submission", "submit_product"}


# V2 tools that change the wiki or Build Studio, and whether they only check by default.
_V2_DRY_RUN_DEFAULT = {
    "save_wiki_page": False,
    "submit_review": False,
    "move_wiki_page": True,
    "delete_wiki_page": True,
    "upload_wiki_image": False,
    "generate_3d_model": False,
    "register_3d_model": False,
    "create_model_upload_session": False,
    "delete_3d_model": True,
    "set_case_finishes": False,
    "get_3d_render_job": False,
}
_UNKNOWN_CODES = {
    "outcome_unknown",
    "save_outcome_unknown",
    "move_outcome_unknown",
    "delete_outcome_unknown",
    "studio_outcome_unknown",
}
# Fields read from a request or response that was cut off at the log's body limit.
_FLAGS = (
    "saved published moved deleted updated verified dry_run already_applied publish_blocked status "
    "error_code error revision_id failed_count job_id sessionId"
).split()
_FLAG = re.compile(rf'"({"|".join(_FLAGS)})"\s*:\s*(true|false|null|-?\d+|"[^"]*")')
_TEXT_FIELD = re.compile(r'"text"\s*:\s*(?=")')


_ARGUMENT = re.compile(
    r'(?<!\\)"(page_title|product_title|title|job_id|dry_run)"\s*:\s*(true|false|"(?:[^"\\]|\\.)*")'
)
_NAME = re.compile(r'(?<!\\)"name"\s*:\s*"([a-z0-9_]+)"')
_ID = re.compile(r'(?<!\\)"id"\s*:\s*(\d+|"[^"\\]*")')


def _account(record):
    """Return the wiki account that bearer authentication verified for this request."""
    for note in record.get("notes") or []:
        if note.get("event") == "access_token" and note.get("result") == "ok":
            return note.get("subject") or ""
    return ""


def _json(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _messages(body):
    """Yield JSON-RPC messages from a JSON body or from the data lines of an SSE body."""
    if "json" in body:
        yield body["json"]
        return
    for line in str(body.get("text") or "").splitlines():
        if line.startswith("data:"):
            yield _json(line[5:])


def _cut_off_request(text):
    """Read a V2 call whose request passed the log's body limit, such as a full article.

    Only V2 calls are recovered, so counts of older logs do not change.
    """
    name = next((name for name in _NAME.findall(text) if name in _V2_DRY_RUN_DEFAULT), None)
    if not name or not re.search(r'(?<!\\)"method"\s*:\s*"tools/call"', text):
        return None
    arguments: dict = {}
    for key, value in _ARGUMENT.findall(text):
        arguments.setdefault(key, _json(value))
    found = _ID.search(text)
    return {
        "method": "tools/call",
        "id": _json(found[1]) if found else None,
        "params": {"name": name, "arguments": arguments},
    }


def _cut_off_result(text):
    """Read a truncated response: its first text block if whole, else its leading flags."""
    if field := _TEXT_FIELD.search(text):
        try:
            block, _ = json.JSONDecoder().raw_decode(text, field.end())
        except ValueError:
            pass
        else:
            if isinstance(data := _json(block), dict):
                return data
    found: dict = {}
    for name, value in _FLAG.findall(re.sub(r'\\+(?=")', "", text)):
        # The first occurrence is the outermost one; nested file reports come later.
        found.setdefault(name, _json(value))
    return found or None


def _tool_result(body, request_id):
    """Return the tool's result object, or None if the log does not contain one."""
    if not isinstance(body, dict):
        return None
    for message in _messages(body):
        if not isinstance(message, dict) or (
            request_id is not None and message.get("id") != request_id
        ):
            continue
        if message.get("error"):
            return {"error": "protocol_error"}
        result = message.get("result")
        if not isinstance(result, dict):
            data = _json(result)
            if isinstance(data, dict):
                return data
            continue
        if result.get("isError"):
            return {"error": "tool_error"}
        data = result.get("structuredContent")
        if isinstance(data, dict):
            # Results without an object schema are wrapped as {"result": ...}.
            inner = data.get("result")
            return inner if set(data) == {"result"} and isinstance(inner, dict) else data
        for block in result.get("content") or []:
            if isinstance(block, dict) and isinstance(data := _json(block.get("text")), dict):
                return data
    return _cut_off_result(str(body["text"])) if body.get("truncated") and "text" in body else None


def _any_failed(items, failed):
    return any(isinstance(item, dict) and failed(item) for item in items or [])


def _write_outcome(tool, data):
    """Classify a completed write as success, partial or pending; None means it failed."""
    status = data.get("status")
    if tool in {"save_wiki_page", "submit_review"}:
        if data.get("saved") is not True:
            return None
        review_list = data.get("review_list")
        partial = _any_failed(
            data.get("photos"), lambda item: item.get("status") == "failed"
        ) or _any_failed([review_list], lambda item: item.get("status") == "failed")
        return "partial" if partial else "success"
    if tool == "move_wiki_page":
        return "success" if data.get("moved") is True and data.get("verified") is True else None
    if tool == "delete_wiki_page":
        if data.get("deleted") is not True or data.get("verified") is not True:
            return None
        kept = _any_failed(data.get("file_deletions"), lambda item: item.get("deleted") is not True)
        return "partial" if kept else "success"
    if data.get("error"):
        return None
    if tool == "delete_3d_model":
        return "success" if data.get("deleted") is True else None
    if tool == "set_case_finishes":
        return "success" if data.get("updated") is True else None
    if tool == "create_model_upload_session":
        return "success" if data.get("sessionId") else None
    if status == "verified":
        return "partial" if data.get("failed_count") else "success"
    if status in {"queued", "running", "pending"}:
        return "pending"
    if status in {"ready", "approved", "draft"}:
        return "partial" if data.get("publish_blocked") else "success"
    return None


def _v2_call(call):
    """Classify one V2 call and name the account and page it concerns."""
    tool, arguments, data = call["tool"], call["arguments"], call.get("result")
    known = data or {}
    code = known.get("error_code") or known.get("error") or ""
    dry_run = known.get("dry_run")
    if not isinstance(dry_run, bool):
        dry_run = arguments.get("dry_run", _V2_DRY_RUN_DEFAULT[tool])
    if call.get("status") != 200:
        outcome, code = "failed", code or f"http_{call.get('status')}"
    elif data is None:
        outcome = "unknown"
    elif dry_run:
        outcome = "dry_run"
    elif code in _UNKNOWN_CODES:
        outcome = "unknown"
    else:
        outcome = _write_outcome(tool, data)
        if outcome is None:
            outcome, code = "failed", code or f"{known.get('status') or 'unspecified'}"
    revision = known.get("revision_id")
    return {
        "ts": call["ts"],
        "tool": tool,
        "actor": call.get("actor") or "unknown",
        "subject": str(
            arguments.get("page_title")
            or arguments.get("product_title")
            or arguments.get("title")
            or arguments.get("job_id")
            or known.get("page_title")
            or "unknown"
        ),
        "outcome": outcome,
        "error_code": str(code),
        "ms": call["ms"],
        "revision_id": revision
        if outcome in {"success", "partial"} and type(revision) is int
        else None,
    }


def _count_outcomes(calls, key):
    groups: dict[str, Counter] = {}
    for call in calls:
        groups.setdefault(call[key], Counter())[call["outcome"]] += 1
    return {
        name: {"calls": sum(counts.values()), **counts}
        for name, counts in sorted(
            groups.items(), key=lambda item: (-sum(item[1].values()), item[0])
        )
    }


def summarize_v2(calls):
    """Report V2 writes by outcome, duration, account and page."""
    rows = [_v2_call(call) for call in calls if call["tool"] in _V2_DRY_RUN_DEFAULT]
    if not rows:
        return None
    tools = _count_outcomes(rows, "tool")
    for name, entry in tools.items():
        spent = [row["ms"] for row in rows if row["tool"] == name]
        entry["duration_ms"] = {
            "total": round(sum(spent)),
            "median": round(median(spent)),
            "max": round(max(spent)),
        }
    return {
        "tools": tools,
        "actors": _count_outcomes(rows, "actor"),
        "subjects": _count_outcomes(rows, "subject"),
        "error_codes": dict(
            Counter(row["error_code"] for row in rows if row["error_code"]).most_common()
        ),
        "revisions": sorted({row["revision_id"] for row in rows if row["revision_id"]}),
        "incomplete": [
            {key: value for key, value in row.items() if key != "revision_id"}
            for row in rows
            if row["outcome"] in {"partial", "failed", "unknown", "pending"}
        ],
    }


def _tool_call(record):
    body = (record.get("request") or {}).get("body") or {}
    payload = body.get("json") if isinstance(body, dict) else None
    cut_off = payload is None and isinstance(body, dict) and bool(body.get("truncated"))
    if cut_off:
        payload = _cut_off_request(str(body.get("text") or ""))
    if not isinstance(payload, dict) or payload.get("method") != "tools/call":
        return None
    params = payload.get("params") or {}
    response = (record.get("response") or {}).get("body")
    text = json.dumps(response, ensure_ascii=False)
    account = _account(record)
    found = {
        name: match.group(1)
        for name in ("outcome", "error_code")
        if (match := re.search(_FIELD.format(name), text)) and match.group(1) != "null"
    }
    return {
        "ts": record["ts"],
        "tool": params.get("name") or "",
        "arguments": params.get("arguments") or {},
        "ms": float(record.get("ms") or 0),
        "status": record.get("status"),
        "worker_id": record.get("client_id") or account or "unknown",
        "actor": account or "unknown",
        "response": text,
        "result": _tool_result(response, payload.get("id")),
        "cut_off": cut_off,
        **found,
    }


def read_calls(path, since="", until=""):
    calls = []
    with Path(path).open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            ts = record.get("ts") or ""
            if ts < since or (until and ts > until) or record.get("method") != "POST":
                continue
            if call := _tool_call(record):
                calls.append(call)
    return calls


def for_run(calls, run_key):
    """Later tools carry preparation_id, so follow the IDs that run's prepare calls returned."""
    prepared = {
        match
        for call in calls
        if call["arguments"].get("run_key") == run_key
        for match in _PREPARATION_ID.findall(call["response"])
    }
    return [
        call
        for call in calls
        if call["arguments"].get("run_key") == run_key
        or call["arguments"].get("preparation_id") in prepared
    ]


def _seconds(ts):
    return datetime.fromisoformat(ts).timestamp()


def summarize(calls):
    if not calls:
        return {"calls": 0}
    tools = Counter(call["tool"] for call in calls)
    server_ms: Counter = Counter()
    for call in calls:
        server_ms[call["tool"]] += call["ms"]
    failures = [
        {key: call.get(key) for key in ("ts", "tool", "outcome", "error_code", "status")}
        for call in calls
        if call.get("error_code") or call.get("status") != 200
    ]
    gaps = [
        {"after": left["tool"], "before": right["tool"], "seconds": round(gap)}
        for left, right in zip(calls, calls[1:], strict=False)
        if (gap := _seconds(right["ts"]) - _seconds(left["ts"])) >= _GAP_SEC
    ]
    seen = Counter(
        (call["tool"], json.dumps(call["arguments"], sort_keys=True, ensure_ascii=False))
        for call in calls
        if not call.get("cut_off")  # most arguments are missing, so equality proves nothing
    )
    revisions = sorted(
        {
            int(found)
            for call in calls
            if call["tool"] in _SETTLED_TOOLS
            for found in _REVISION.findall(call["response"])
        }
    )
    last = calls[-1]
    v2 = summarize_v2(calls)
    settled = revisions or (v2 and v2["revisions"])
    return {
        "calls": len(calls),
        "workers": sorted({call.get("worker_id", "unknown") for call in calls}),
        "retries": sum(count - 1 for count in seen.values()),
        "failure_codes": dict(
            Counter(call["error_code"] for call in calls if call.get("error_code")).most_common()
        ),
        "revisions": revisions,
        "follow_up": [] if settled else [f"no revision recorded; last tool {last['tool']}"],
        "started": calls[0]["ts"],
        "finished": calls[-1]["ts"],
        "wall_seconds": round(_seconds(calls[-1]["ts"]) - _seconds(calls[0]["ts"])),
        "server_seconds": round(sum(call["ms"] for call in calls) / 1000, 1),
        "tools": {
            name: {"calls": count, "server_ms": round(server_ms[name])}
            for name, count in tools.most_common()
        },
        "failures": failures,
        "gaps": gaps,
        "outcomes": [
            {"ts": call["ts"], "tool": call["tool"], "outcome": call["outcome"]}
            for call in calls
            if call.get("outcome")
        ],
        **({"v2": v2} if v2 else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-key", default="")
    parser.add_argument("--since", default="")
    parser.add_argument("--until", default="")
    parser.add_argument("--log", default=settings.PLUGIN_REQUEST_LOG_PATH)
    args = parser.parse_args()
    if not (args.run_key or args.since):
        parser.error("--run-key or --since is required")
    calls = read_calls(args.log, args.since, args.until)
    if args.run_key:
        calls = for_run(calls, args.run_key)
    print(json.dumps(summarize(calls), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
