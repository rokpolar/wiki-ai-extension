"""Capture published document image outcomes without an images-to-dataset import."""

from app.core.jsonutil import loads as _loads
from app.core.timeutil import now as _now
from app.images.jobs import append_event, ensure, fetch_job_row
from app.images.photo_field import photo_value
from app.images.views import search_progress
from app.products.revision_boxes import page_boxes
from app.products.wiki_record import read
from app.storage.db import connect


def record_published_result(principal, prepared, snapshot, candidate):
    job_id = prepared.get("image_job_id") or ""
    reflected = photo_value(snapshot.wikitext or "")
    with connect() as conn:
        ensure(conn)
        if job_id:
            row = fetch_job_row(conn, job_id)
            verified = (
                row["match_status"] == "verified"
                and row["rights_status"] == "verified"
                and reflected.replace("_", " ") == (row["wiki_filename"] or "").replace("_", " ")
                and reflected
            )
            conn.execute(
                """UPDATE image_jobs SET page_id=?, result_revision_id=?, reflect_status=?, updated_at=?
                   WHERE job_id=?""",
                (
                    snapshot.page_id,
                    snapshot.revision_id,
                    "verified" if verified else "absent",
                    _now(),
                    job_id,
                ),
            )
            row = fetch_job_row(conn, job_id)
            reason = "" if verified else (row["failure_reason"] or "")
            if not verified and not reason:
                if (
                    search_progress(_loads(row["stages_json"], {}), bool(row["search_complete"]))
                    == "not_started"
                ):
                    reason = "search_not_performed"
        else:
            reason = "search_not_performed"
            verified = False
        append_event(
            conn,
            source_ref=f"published:{prepared['preparation_id']}:{snapshot.revision_id}",
            kind="published",
            owner=principal.username,
            job_id=job_id,
            account_id=principal.account_id,
            wiki_id=principal.wiki_id,
            title=snapshot.page_title,
            page_id=snapshot.page_id,
            result_revision_id=snapshot.revision_id,
            payload={"reflected": bool(verified), "filename": reflected},
        )
    product = prepared.get("product") if isinstance(prepared.get("product"), dict) else {}
    product_id = str(
        product.get("product_id") or f"document:{principal.wiki_id}:{snapshot.page_id}"
    )
    from app.dataset import dataset

    record = {
        "product_id": product_id,
        "model": product.get("model"),
        "category": product.get("category"),
    }
    if product.get("category") and page_boxes(snapshot.wikitext or "").has_revisions:
        # A page with one infobox per hardware revision is exported with the record it
        # publishes, each revision under the Product ID validation gave it.
        product_id = str(candidate.get("product_id") or product_id)
        record = {**read(snapshot, {"category": product["category"]})["record"]}
        record["product_id"] = product_id
    saved = dataset.capture(
        principal.username,
        product_id,
        record,
        snapshot.wikitext or "",
        {"mode": prepared.get("publication_intent"), "preparation_id": prepared["preparation_id"]},
    )
    try:
        dataset.finish(
            principal.username,
            saved["snapshot_id"],
            {
                "published": True,
                "revision_id": snapshot.revision_id,
                "page_id": snapshot.page_id,
                "preparation_id": prepared["preparation_id"],
            },
            photo={
                "included": verified,
                "verified": verified,
                "filename": reflected,
                "reason": reason,
                "checked_revision_id": snapshot.revision_id,
                "absence_verified": not reflected,
            },
        )
    except Exception:
        with connect() as conn:
            ensure(conn)
            append_event(
                conn,
                source_ref=f"tracking:{prepared['preparation_id']}:{snapshot.revision_id}",
                kind="tracking_failed",
                owner=principal.username,
                job_id=job_id,
                account_id=principal.account_id,
                wiki_id=principal.wiki_id,
                title=snapshot.page_title,
                page_id=snapshot.page_id,
                result_revision_id=snapshot.revision_id,
                payload={"published": True, "recoverable": True},
            )
        raise
