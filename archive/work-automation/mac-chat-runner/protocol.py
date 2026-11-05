"""Result contract verified by shared extension fixtures."""

OUTCOMES = {"draft_reported", "published", "review", "done", "empty", "blocked"}


def validate_report(report: object, nonce: str):
    fields = {
        "nonce",
        "outcome",
        "item_id",
        "draft_id",
        "reason",
    }
    if isinstance(report, dict) and report.get("outcome") == "published":
        fields.add("revision_id")
    if isinstance(report, dict) and "submission" in report:
        fields.add("submission")
        submission = report["submission"]
        if (
            not isinstance(submission, dict)
            or set(submission) != {"preparation_id", "idempotency_key", "receipt_token"}
            or not all(
                isinstance(v, str) and 0 < len(v) <= 160 for v in submission.values()
            )
        ):
            raise ValueError("invalid_submission_reference")
    if not isinstance(report, dict) or set(report) != fields:
        raise ValueError("invalid_report_fields")
    if report["nonce"] != nonce or report["outcome"] not in OUTCOMES:
        raise ValueError("invalid_report_identity")
    for name in ("item_id", "draft_id", "reason"):
        if (
            not isinstance(report[name], str)
            or len(report[name].encode("utf-16-le")) // 2 > 2000
        ):
            raise ValueError("invalid_report_value")
    if report["outcome"] in {"draft_reported", "published"} and not (
        report["item_id"] and report["draft_id"]
    ):
        raise ValueError("draft_id_required")
    if report["outcome"] == "published" and (
        type(report["revision_id"]) is not int
        or not 0 < report["revision_id"] <= 9007199254740991
    ):
        raise ValueError("published_revision_required")
    if report["outcome"] in {"review", "done"} and not report["item_id"]:
        raise ValueError("item_id_required")
