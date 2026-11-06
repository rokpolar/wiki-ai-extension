"""Private execution records, never review drafts. Transactions do not include network I/O."""

import json
import time

from app.plugin import store


def initialize(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS document_preparations (
            preparation_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
            run_key TEXT NOT NULL, title_key TEXT NOT NULL, payload_json TEXT NOT NULL,
            UNIQUE(account_id,wiki_id,run_key,title_key)
        );
        CREATE TABLE IF NOT EXISTS document_submissions (
            submission_id TEXT PRIMARY KEY, preparation_id TEXT NOT NULL, request_key TEXT NOT NULL,
            fingerprint TEXT NOT NULL, payload_json TEXT NOT NULL, state TEXT NOT NULL,
            attempt_json TEXT, result_json TEXT, updated_at REAL NOT NULL,
            UNIQUE(preparation_id,request_key)
        );
        CREATE TABLE IF NOT EXISTS document_publications (
            submission_id TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL,
            wiki_id TEXT NOT NULL, product_id TEXT, page_title TEXT NOT NULL,
            content_hash TEXT NOT NULL, revision_id INTEGER NOT NULL, url TEXT NOT NULL,
            published_at REAL NOT NULL, result_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS publication_targets (
            wiki_id TEXT NOT NULL, title_key TEXT NOT NULL, subject_id TEXT NOT NULL,
            PRIMARY KEY(wiki_id,title_key)
        );
    """)


def title_key(title):
    return title.replace("_", " ").strip()


def claim_target(conn, wiki_id, title, subject_id):
    key = title_key(title)
    # Include attempts created by pre-upgrade releases before this target table existed.
    active = conn.execute(
        "SELECT draft_id,binding_json FROM draft_publish_attempts "
        "WHERE status IN ('publishing','uncertain')"
    ).fetchall()
    for row in active:
        bound = json.loads(row["binding_json"])
        if (
            bound.get("wiki_id") == wiki_id
            and title_key(bound["page_title"]) == key
            and row["draft_id"] != subject_id
        ):
            raise ValueError("publication_in_progress")
    conn.execute(
        "INSERT OR IGNORE INTO publication_targets VALUES (?,?,?)", (wiki_id, key, subject_id)
    )
    row = conn.execute(
        "SELECT subject_id FROM publication_targets WHERE wiki_id=? AND title_key=?", (wiki_id, key)
    ).fetchone()
    if row[0] != subject_id:
        raise ValueError("publication_in_progress")


def release_target(conn, subject_id):
    conn.execute("DELETE FROM publication_targets WHERE subject_id=?", (subject_id,))


def preparation(principal, preparation_id):
    with store.connect() as conn:
        row = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE preparation_id=? AND account_id=? AND wiki_id=?",
            (preparation_id, principal.account_id, principal.wiki_id),
        ).fetchone()
    if not row:
        raise PermissionError("document_preparation_not_owned")
    return json.loads(row[0])


def has_preparation(principal, run_key, page_title):
    with store.connect() as conn:
        return bool(
            conn.execute(
                "SELECT 1 FROM document_preparations WHERE account_id=? AND wiki_id=? "
                "AND run_key=? AND title_key=?",
                (principal.account_id, principal.wiki_id, run_key, title_key(page_title)),
            ).fetchone()
        )


def save_preparation(principal, payload):
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        contract = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE account_id=? AND wiki_id=? AND run_key=? LIMIT 1",
            (principal.account_id, principal.wiki_id, payload["run_key"]),
        ).fetchone()
        if contract:
            old = json.loads(contract[0])
            if (old["publication_intent"], old["draft_backend"]) != (
                payload["publication_intent"],
                payload["draft_backend"],
            ):
                raise ValueError("immutable_execution_contract")
        conn.execute(
            "INSERT OR IGNORE INTO document_preparations VALUES (?,?,?,?,?,?)",
            (
                payload["preparation_id"],
                principal.account_id,
                principal.wiki_id,
                payload["run_key"],
                title_key(payload["page_title"]),
                json.dumps(payload),
            ),
        )
        saved = json.loads(
            conn.execute(
                "SELECT payload_json FROM document_preparations WHERE account_id=? AND wiki_id=? AND run_key=? AND title_key=?",
                (
                    principal.account_id,
                    principal.wiki_id,
                    payload["run_key"],
                    title_key(payload["page_title"]),
                ),
            ).fetchone()[0]
        )
        if (saved["publication_intent"], saved["product"], saved["draft_backend"]) != (
            payload["publication_intent"],
            payload["product"],
            payload["draft_backend"],
        ):
            raise ValueError("immutable_execution_contract")
    return saved


def attach_image_job(principal, preparation_id, job_id):
    """Fill a missing image job on an existing preparation without changing its contract."""
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE preparation_id=? AND account_id=? AND wiki_id=?",
            (preparation_id, principal.account_id, principal.wiki_id),
        ).fetchone()
        if not row:
            raise PermissionError("document_preparation_not_owned")
        payload = json.loads(row[0])
        if payload.get("image_job_id"):
            return payload
        payload["image_job_id"] = job_id
        conn.execute(
            "UPDATE document_preparations SET payload_json=? WHERE preparation_id=?",
            (json.dumps(payload), preparation_id),
        )
    return payload


QUESTION_OPEN = "open"
QUESTION_DECLINED = "declined"
QUESTION_REDIRECTED = "redirected"
_REDIRECTS = {"change_target", "review_title_change"}
_QUESTION_FIELDS = ("code", "field", "message", "question", "choices", "issue_id")


def _update_preparation(principal, preparation_id, change):
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE preparation_id=? AND account_id=? AND wiki_id=?",
            (preparation_id, principal.account_id, principal.wiki_id),
        ).fetchone()
        if not row:
            raise PermissionError("document_preparation_not_owned")
        payload = json.loads(row[0])
        before = json.dumps(payload.get("question_state"), sort_keys=True)
        change(payload)
        if json.dumps(payload.get("question_state"), sort_keys=True) != before:
            conn.execute(
                "UPDATE document_preparations SET payload_json=? WHERE preparation_id=?",
                (json.dumps(payload), preparation_id),
            )
    return payload


def record_questions(principal, preparation_id, questions, candidate_hash, base_revision_id):
    """Keep raised questions on the preparation. Text, drafts and locks are not stored.

    The same issue_id updates one entry, and an issue the candidate no longer
    raises becomes resolved. A declined or redirected question keeps that status.
    """
    raised = {question["issue_id"]: question for question in questions}

    def change(payload):
        state = payload.get("question_state")
        if state is None:
            if not raised:
                return
            state = payload["question_state"] = {}
        now = time.time()
        for issue_id, question in raised.items():
            entry = state.get(issue_id)
            if entry is None:
                entry = state[issue_id] = {"status": QUESTION_OPEN, "first_seen": now}
            elif entry["status"] == "resolved":
                entry["status"] = QUESTION_OPEN
            entry.update(
                {name: question.get(name) for name in _QUESTION_FIELDS},
                candidate_hash=candidate_hash,
                base_revision_id=base_revision_id,
            )
        for issue_id, entry in state.items():
            if issue_id not in raised and entry["status"] == QUESTION_OPEN:
                entry.update(status="resolved", resolved_at=now)

    return _update_preparation(principal, preparation_id, change)


def record_answers(principal, preparation_id, answers):
    """Store a choice for a question this preparation really raised."""

    def change(payload):
        state = payload.get("question_state") or {}
        for answer in answers:
            entry = state.get(answer.get("issue_id"))
            effect = answer.get("effect")
            if not entry or effect not in {c["effect"] for c in entry.get("choices") or []}:
                raise ValueError("invalid_question_answer")
            entry["answer"] = {"effect": effect, "text": str(answer.get("answer") or "")[:500]}
            entry["answered_at"] = time.time()
            if effect in _REDIRECTS:
                entry["status"] = QUESTION_REDIRECTED

    return _update_preparation(principal, preparation_id, change)


def decline_questions(principal, preparation_id, issue_ids, action):
    def change(payload):
        state = payload.get("question_state") or {}
        for issue_id in issue_ids:
            if issue_id in state:
                state[issue_id].update(status=QUESTION_DECLINED, declined_action=action)

    return _update_preparation(principal, preparation_id, change)


def _pending(payload):
    return [
        {
            "preparation_id": payload["preparation_id"],
            "page_title": payload["page_title"],
            "base_revision_id": entry.get("base_revision_id"),
            "candidate_hash": entry.get("candidate_hash"),
            **{name: entry.get(name) for name in ("issue_id", "code", "question", "choices")},
        }
        for entry in (payload.get("question_state") or {}).values()
        if entry["status"] == QUESTION_OPEN
    ]


def run_payloads(principal, run_key):
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE account_id=? AND wiki_id=? AND run_key=? ORDER BY rowid",
            (principal.account_id, principal.wiki_id, run_key),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def open_questions(principal, run_key):
    """Newest preparation wins when a revision conflict made a second one for a title."""
    newest = {}
    for payload in run_payloads(principal, run_key):
        newest[title_key(payload["page_title"])] = _pending(payload)
    return [item for items in newest.values() for item in items]


def latest_submission(preparation_id):
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT state,result_json FROM document_submissions WHERE preparation_id=? ORDER BY updated_at",
            (preparation_id,),
        ).fetchall()
    published = [row for row in rows if row["state"] == "published"]
    row = published[-1] if published else rows[-1] if rows else None
    return dict(row) if row else None


def submission(preparation_id, key):
    with store.connect() as conn:
        row = conn.execute(
            "SELECT * FROM document_submissions WHERE preparation_id=? AND request_key=?",
            (preparation_id, key),
        ).fetchone()
    return dict(row) if row else None


def register(prepared, key, payload):
    fingerprint = store.digest(payload)
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute(
            "SELECT * FROM document_submissions WHERE preparation_id=? AND request_key=?",
            (prepared["preparation_id"], key),
        ).fetchone()
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise ValueError("idempotency_conflict")
            return dict(previous)
        # A changed payload cannot leapfrog an uncertain write, including another preparation.
        busy = conn.execute(
            "SELECT s.submission_id FROM document_submissions s JOIN document_preparations p "
            "ON p.preparation_id=s.preparation_id WHERE p.wiki_id=? AND p.title_key=? "
            "AND s.state IN ('publishing','uncertain') LIMIT 1",
            (prepared["wiki_id"], title_key(prepared["page_title"])),
        ).fetchone()
        if busy:
            raise ValueError("previous_submission_unresolved")
        subject = store.new_id("sub")
        conn.execute(
            "INSERT INTO document_submissions VALUES (?,?,?,?,?,'pending',NULL,NULL,?)",
            (
                subject,
                prepared["preparation_id"],
                key,
                fingerprint,
                json.dumps(payload),
                time.time(),
            ),
        )
    return submission(prepared["preparation_id"], key)


def finish(row, result, state):
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute(
            "UPDATE document_submissions SET state=?,result_json=?,updated_at=? "
            "WHERE submission_id=? AND state=? AND attempt_json IS ?",
            (
                state,
                json.dumps(result),
                time.time(),
                row["submission_id"],
                row["state"],
                row.get("attempt_json"),
            ),
        )
        if changed.rowcount and state not in {"publishing", "uncertain"}:
            release_target(conn, row["submission_id"])
        if not changed.rowcount:
            current = conn.execute(
                "SELECT * FROM document_submissions WHERE submission_id=?", (row["submission_id"],)
            ).fetchone()
            if current["result_json"]:
                return json.loads(current["result_json"])
            return dict(
                outcome=current["state"],
                published=current["state"] == "published",
                submission_id=row["submission_id"],
                next_action="Recover the SAME submission; a newer attempt owns its state.",
            )
    return result


def claim(prepared, row, candidate, principal):
    now = time.time()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT * FROM document_submissions WHERE submission_id=?", (row["submission_id"],)
        ).fetchone()
        if current["state"] == "published":
            return None
        if current["state"] != "pending":
            return None
        if current["attempt_json"]:
            return None  # Recover an existing attempt before deciding whether it can be retried.
        claim_target(conn, principal.wiki_id, prepared["page_title"], row["submission_id"])
        bound = {
            **principal.profile(),
            "subject_id": row["submission_id"],
            "page_title": prepared["page_title"],
            "mode": prepared["page_mode"],
            "base_revision_id": prepared["base_revision_id"],
            "content_hash": candidate["content_hash"],
            "candidate_hash": candidate["candidate_hash"],
        }
        attempt = dict(
            attempt_id=store.new_id("pat"),
            binding_json=json.dumps(bound),
            created_at=now,
            submitted_at=now,
            approval_channel="host_action",
        )
        payload = json.loads(current["payload_json"])
        payload["_candidate"] = candidate
        conn.execute(
            "UPDATE document_submissions SET state='publishing',attempt_json=?,payload_json=?,updated_at=? WHERE submission_id=?",
            (json.dumps(attempt), json.dumps(payload), now, row["submission_id"]),
        )
    return attempt


def retry(prepared, row):
    from app.core.config import settings

    now = time.time()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT * FROM document_submissions WHERE submission_id=?", (row["submission_id"],)
        ).fetchone()
        attempt = json.loads(current["attempt_json"])
        wait = (
            settings.PLUGIN_PUBLISH_LEASE_SEC
            if current["state"] == "publishing"
            else settings.PLUGIN_PUBLISH_RETRY_GRACE_SEC
        )
        if (
            current["state"] not in {"publishing", "uncertain"}
            or current["updated_at"] > now - wait
        ):
            return None
        claim_target(conn, prepared["wiki_id"], prepared["page_title"], row["submission_id"])
        attempt["submitted_at"] = now
        conn.execute(
            "UPDATE document_submissions SET state='publishing',attempt_json=?,updated_at=? WHERE submission_id=?",
            (json.dumps(attempt), now, row["submission_id"]),
        )
    return attempt


def confirm(prepared, row, candidate, snapshot, result):
    if type(snapshot.revision_id) is not int or snapshot.revision_id <= 0:
        raise ValueError("publication_unconfirmed")
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR IGNORE INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                row["submission_id"],
                prepared["owner"],
                prepared["account_id"],
                prepared["wiki_id"],
                candidate.get("product_id"),
                snapshot.page_title,
                candidate["content_hash"],
                snapshot.revision_id,
                snapshot.url,
                time.time(),
                json.dumps(result),
            ),
        )
        conn.execute(
            "UPDATE document_submissions SET state='published',result_json=?,updated_at=? WHERE submission_id=?",
            (json.dumps(result), time.time(), row["submission_id"]),
        )
        release_target(conn, row["submission_id"])
    return result
