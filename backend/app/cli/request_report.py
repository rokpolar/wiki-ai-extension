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


def _tool_call(record):
    body = (record.get("request") or {}).get("body") or {}
    payload = body.get("json") if isinstance(body, dict) else None
    if not isinstance(payload, dict) or payload.get("method") != "tools/call":
        return None
    params = payload.get("params") or {}
    response = (record.get("response") or {}).get("body")
    text = json.dumps(response, ensure_ascii=False)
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
        "worker_id": record.get("client_id") or "unknown",
        "response": text,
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
    server_ms = Counter()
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
    return {
        "calls": len(calls),
        "workers": sorted({call.get("worker_id", "unknown") for call in calls}),
        "retries": sum(count - 1 for count in seen.values()),
        "failure_codes": dict(
            Counter(call["error_code"] for call in calls if call.get("error_code")).most_common()
        ),
        "revisions": revisions,
        "follow_up": [] if revisions else [f"no revision recorded; last tool {last['tool']}"],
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
