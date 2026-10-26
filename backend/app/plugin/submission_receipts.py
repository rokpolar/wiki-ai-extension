"""Read-only preparation capability for Firefox delivery reconciliation."""

import hmac
import json

from starlette.responses import JSONResponse

from app.core.async_io import run_sync
from app.storage.pipeline import connect


def lookup(preparation_id, request_key, token):
    if not token or len(token) > 128 or len(preparation_id) > 160 or len(request_key) > 160:
        raise ValueError("receipt_not_found")
    with connect() as conn:
        from app.plugin.publication_history import receipt_for

        row = conn.execute(
            "SELECT payload_json FROM product_preparations WHERE preparation_id=?",
            (preparation_id,),
        ).fetchone()
        payload = json.loads(row[0]) if row else {}
        if not hmac.compare_digest(payload.get("receipt_token", "").encode(), token.encode()):
            result = receipt_for(conn, preparation_id, request_key, token=token)
            if result is None:
                raise ValueError("receipt_not_found")
        else:
            submitted = conn.execute(
                "SELECT result_json FROM product_submissions WHERE preparation_id=? AND request_key=?",
                (preparation_id, request_key),
            ).fetchone()
            result = json.loads(submitted[0]) if submitted and submitted[0] else {}
    # This capability cannot read article text, source data, other preparations,
    # private drafts, or perform any mutation.
    return {
        key: result[key]
        for key in (
            "receipt",
            "outcome",
            "published",
            "revision_id",
            "draft_id",
            "already",
            "data_saved",
            "content_action",
        )
        if key in result
    }


def register(mcp):
    @mcp.custom_route("/automation/submission-receipt", methods=["GET"])
    async def receipt(request):
        auth = request.headers.get("authorization", "")
        try:
            if not auth.startswith("Bearer "):
                raise ValueError("receipt_not_found")
            result = await run_sync(
                lookup,
                request.query_params.get("preparation_id", ""),
                request.query_params.get("idempotency_key", ""),
                auth[7:],
            )
        except ValueError:
            return JSONResponse(
                {"error_code": "receipt_not_found"},
                status_code=404,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
