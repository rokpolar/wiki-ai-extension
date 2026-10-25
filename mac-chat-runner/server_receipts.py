"""Verify a final marker against the server ledger, never against model prose."""

import http.client
import json
from urllib.parse import urlencode, urlsplit


def fetch_receipt(wiki, submission):
    target = urlsplit(wiki)
    if (
        (
            target.scheme != "https"
            and not (
                target.scheme == "http"
                and target.hostname in {"127.0.0.1", "localhost"}
            )
        )
        or target.username
        or target.password
        or target.query
        or target.fragment
    ):
        raise ValueError("invalid_receipt_origin")
    connection = (
        http.client.HTTPSConnection
        if target.scheme == "https"
        else http.client.HTTPConnection
    )(target.netloc, timeout=10)
    query = urlencode(
        {key: submission[key] for key in ("preparation_id", "idempotency_key")}
    )
    try:
        connection.request(
            "GET",
            target.path.rstrip("/") + "/automation/submission-receipt?" + query,
            headers={
                "Authorization": "Bearer " + submission["receipt_token"],
                "Accept": "application/json",
            },
        )
        response = connection.getresponse()
        body = response.read(128 * 1024 + 1)
        if response.status != 200 or len(body) > 128 * 1024:
            raise ValueError("server_receipt_unavailable")
        return json.loads(body)
    except http.client.HTTPException as exc:
        raise ValueError("server_receipt_unavailable") from exc
    finally:
        connection.close()


def verify_submission(intent, seed, report):
    submission = report.get("submission")
    if not submission:
        raise ValueError("server_receipt_required")
    result = fetch_receipt(intent["wiki"], submission)
    if not isinstance(result, dict) or not isinstance(result.get("receipt"), dict):
        raise ValueError("server_receipt_unavailable")
    receipt = result.get("receipt") or {}
    expected = {
        "run_key": intent["run_key"],
        "mode": intent["mode"],
        "publication_intent": intent["mode"],
        "draft_backend": intent.get("draft_backend", "legacy"),
        "preparation_id": submission["preparation_id"],
        "idempotency_key": submission["idempotency_key"],
    }
    if any(receipt.get(k) != v for k, v in expected.items()):
        raise ValueError("server_receipt_binding_mismatch")
    if intent["account"] not in {
        receipt.get("username"),
        receipt.get("account_id"),
    } or receipt.get("wiki_url", "").rstrip("/") != intent["wiki"].rstrip("/"):
        raise ValueError("server_receipt_account_mismatch")
    product = receipt.get("product") or {}
    if any(
        product.get(k, "").strip().casefold() != seed.get(k, "").strip().casefold()
        for k in ("category", "manufacturer", "model")
    ):
        raise ValueError("server_receipt_product_mismatch")
    if report["outcome"] == "published":
        revision = result.get("revision_id")
        if (
            not result.get("published")
            or type(revision) is not int
            or revision <= 0
            or revision != report["revision_id"]
            or receipt.get("revision_id") != revision
        ):
            raise ValueError("server_publication_unconfirmed")
    elif result.get("outcome") != report["outcome"]:
        raise ValueError("server_outcome_mismatch")
    if report["draft_id"] != (result.get("draft_id") or ""):
        raise ValueError("server_draft_mismatch")
    return receipt
