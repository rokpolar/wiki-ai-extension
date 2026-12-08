"""Record provider usage and failures without retaining prompts or credentials."""

import time

import requests

from sffwiki_rag.budget import reserve_provider_call
from sffwiki_rag.transport import post_json


def request_model(endpoint, payload, headers, trace=None, *, stage):
    budget, ticket = reserve_provider_call(trace, stage, payload)
    started = time.perf_counter()
    event = {
        "action": "model_call",
        "stage": stage,
        "model": payload.get("model"),
        "usage_reported": False,
    }
    try:
        response = post_json(endpoint, payload, headers, budget)
        event["http_status"] = getattr(response, "status_code", 200)
        if trace is not None or budget is not None:
            try:
                envelope = response.json()
                if isinstance(envelope.get("model"), str):
                    event["served_model"] = envelope["model"]
                usage = envelope.get("usage", {})
                counts = {
                    key: usage[key]
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                    if type(usage.get(key)) is int and usage[key] >= 0
                }
                event["usage_reported"] = len(counts) == 3
                event["tokens"] = counts
                choice = envelope.get("choices", [{}])[0]
                event["finish_reason"] = choice.get("finish_reason")
                event["refused"] = bool(choice.get("message", {}).get("refusal"))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                event["response_metadata_unavailable"] = True
        return response
    except requests.RequestException as exc:
        event["error"] = type(exc).__name__
        raise
    finally:
        event["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
        if trace is not None:
            trace.append(event)
        if budget is not None:
            budget.record_call(event, ticket)


def usage_metrics(trace):
    calls = [t for t in trace if t["action"] == "model_call"]
    reported = [t for t in calls if t["usage_reported"]]
    embedding_calls = [t for t in trace if t["action"] == "embedding_call"]
    embedding_reported = [t for t in embedding_calls if t["usage_reported"]]
    return {
        "embedding_calls": len(embedding_calls),
        "embedding_usage_complete": len(embedding_calls) == len(embedding_reported),
        "embedding_tokens": sum(t["total_tokens"] for t in embedding_reported)
        if embedding_reported or not embedding_calls
        else None,
        "model_calls": len(calls),
        "usage_reported_calls": len(reported),
        "usage_complete": len(reported) == len(calls),
        "model_latency_ms": round(sum(t["latency_ms"] for t in calls), 2),
        "tokens": {
            key: sum(t["tokens"][key] for t in reported) if reported or not calls else None
            for key in ("prompt_tokens", "completion_tokens", "total_tokens")
        },
    }
