"""Result contract verified by shared extension fixtures."""

OUTCOMES = {"draft_reported", "review", "done", "empty", "blocked"}


def validate_report(report: object, nonce: str):
    if not isinstance(report, dict) or set(report) != {
        "nonce",
        "outcome",
        "item_id",
        "draft_id",
        "reason",
    }:
        raise ValueError("invalid_report_fields")
    if report["nonce"] != nonce or report["outcome"] not in OUTCOMES:
        raise ValueError("invalid_report_identity")
    for name in ("item_id", "draft_id", "reason"):
        if not isinstance(report[name], str) or len(report[name].encode("utf-16-le")) // 2 > 2000:
            raise ValueError("invalid_report_value")
    if report["outcome"] == "draft_reported" and not (report["item_id"] and report["draft_id"]):
        raise ValueError("draft_id_required")
    if report["outcome"] in {"review", "done"} and not report["item_id"]:
        raise ValueError("item_id_required")
