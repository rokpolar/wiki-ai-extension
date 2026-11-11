"""Merge abandoned title-keyed image jobs into the page job of the same product.

Default previews only. --apply sets merged_into and records an event; nothing is deleted.

python -m app.cli.image_job_repair
python -m app.cli.image_job_repair --apply
"""

import argparse
import json

from app.plugin.photo_acquisition import append_event, ensure
from app.storage.db import transaction
from app.storage.pipeline import connect


def _has_candidates(row):
    return bool(json.loads(row["selected_json"] or "{}").get("candidates"))


def _has_result(row):
    return bool(row["wiki_filename"] or row["upload_status"] in {"uploaded", "recovered"})


def _published(conn, job_id):
    return conn.execute(
        """SELECT 1 FROM document_preparations p JOIN document_submissions s
           ON s.preparation_id=p.preparation_id
           WHERE json_extract(p.payload_json,'$.image_job_id')=? AND s.state='published' LIMIT 1""",
        (job_id,),
    ).fetchone()


def plan(conn):
    """Each orphan needs exactly one page job for its product, and nothing worth keeping."""
    rows = conn.execute(
        "SELECT * FROM image_jobs WHERE product_id!='' AND merged_into IS NULL ORDER BY job_id"
    ).fetchall()
    groups = {}
    for row in rows:
        groups.setdefault(
            (row["account_id"], row["wiki_id"], row["owner"], row["product_id"]), []
        ).append(row)
    actions = []
    for group in groups.values():
        keepers = [row for row in group if row["page_id"]]
        for orphan in (row for row in group if not row["page_id"]):
            hold = None
            if len(keepers) != 1:
                hold = "page_job_not_unique"
            elif _has_result(orphan) or _published(conn, orphan["job_id"]):
                hold = "orphan_has_result"
            elif _has_candidates(orphan) and _has_candidates(keepers[0]):
                hold = "both_have_candidates"
            actions.append(
                {
                    "job_id": orphan["job_id"],
                    "page_title": orphan["page_title"],
                    "product_id": orphan["product_id"],
                    "merge_into": keepers[0]["job_id"] if len(keepers) == 1 else None,
                    "hold": hold,
                }
            )
    return actions


def repair(*, apply=False):
    with connect() as conn:
        ensure(conn)
        with transaction(conn):
            actions = plan(conn)
            for action in actions:
                if apply and not action["hold"]:
                    row = conn.execute(
                        "SELECT * FROM image_jobs WHERE job_id=?", (action["job_id"],)
                    ).fetchone()
                    conn.execute(
                        "UPDATE image_jobs SET merged_into=? WHERE job_id=?",
                        (action["merge_into"], action["job_id"]),
                    )
                    append_event(
                        conn,
                        source_ref=f"merge:{action['job_id']}",
                        kind="job_merged",
                        owner=row["owner"],
                        job_id=action["job_id"],
                        account_id=row["account_id"],
                        wiki_id=row["wiki_id"],
                        payload={"merged_into": action["merge_into"]},
                    )
    return {"applied": apply, "actions": actions}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(repair(apply=args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
