"""Input contract for subsequent, human-reviewed ChatGPT Web audit results."""

CHECKS = ("identity", "facts", "sources", "sku", "images")
PRIORITIES = ("UNASSESSED", "LOW", "MEDIUM", "HIGH", "CRITICAL")
REVIEW_STATES = ("COMPLETED", "HELD", "FAILED", "NEEDS_USER_INPUT")
IDENTITY_FIELDS = ("manufacturer", "model", "variant", "hardware_revision", "model_number")


def identity_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(IDENTITY_FIELDS),
        "properties": {
            key: {"type": ["string", "null"], "minLength": 1, "pattern": r"\S"}
            for key in IDENTITY_FIELDS
        },
    }


def result_schema():
    text = {"type": "string", "minLength": 1, "pattern": r"\S"}
    refs = {"type": "array", "items": text, "uniqueItems": True}
    check = {
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "details", "evidence_refs"],
        "properties": {
            "status": {"enum": ["VERIFIED", "NOT_VERIFIED", "NOT_APPLICABLE", "CONFLICT"]},
            "details": text,
            "evidence_refs": refs,
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "SFFWiki ChatGPT Web product quality result v1",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "schema_version",
            "result_id",
            "page_id",
            "wiki_title",
            "wiki_revision_id",
            "batch_id",
            "session_id",
            "reviewer",
            "checked_at",
            "review_status",
            "priority",
            "summary",
            "projection_valid",
            "checks",
            "evidence",
            "findings",
            "questions",
        ],
        "properties": {
            "schema_version": {"const": 1},
            "result_id": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$"},
            "page_id": {"type": "integer", "minimum": 1},
            "wiki_title": text,
            "wiki_revision_id": {"type": "integer", "minimum": 1},
            "batch_id": {"type": "string", "pattern": r"^B[0-9]{3}$"},
            "session_id": text,
            "reviewer": {
                "type": "object",
                "additionalProperties": False,
                "required": ["execution_path", "name"],
                "properties": {"execution_path": {"const": "CHATGPT_WEB"}, "name": text},
            },
            "checked_at": {"type": "string", "format": "date-time"},
            "review_status": {"enum": list(REVIEW_STATES)},
            "priority": {"enum": [None, *PRIORITIES]},
            "summary": text,
            "projection_valid": {"type": "boolean"},
            "latest_wiki_read": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "lookup_kind",
                    "page_id",
                    "wiki_title",
                    "wiki_revision_id",
                    "wiki_exists",
                    "checked_at",
                    "evidence_ref",
                ],
                "properties": {
                    "lookup_kind": {"const": "LATEST_PAGE_QUERY"},
                    "page_id": {"type": "integer", "minimum": 1},
                    "wiki_title": text,
                    "wiki_revision_id": {"type": "integer", "minimum": 1},
                    "wiki_exists": {"const": True},
                    "checked_at": {"type": "string", "format": "date-time"},
                    "evidence_ref": text,
                    "observed_identity": identity_schema(),
                },
            },
            "checks": {
                "type": "object",
                "additionalProperties": False,
                "required": list(CHECKS),
                "properties": {key: check for key in CHECKS},
            },
            "evidence": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["evidence_id", "kind", "url", "locator", "checked_at", "scope"],
                    "properties": {
                        "evidence_id": text,
                        "kind": {
                            "enum": [
                                "manufacturer",
                                "technical_review",
                                "retailer",
                                "measurement",
                                "wiki_snapshot",
                                "image_license",
                                "user_decision",
                            ]
                        },
                        "url": {"type": "string", "format": "uri"},
                        "locator": text,
                        "checked_at": {"type": "string", "format": "date-time"},
                        "scope": text,
                    },
                },
            },
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["finding_id", "severity", "summary", "evidence_refs", "status"],
                    "properties": {
                        "finding_id": text,
                        "severity": {"enum": list(PRIORITIES[1:])},
                        "summary": text,
                        "evidence_refs": refs,
                        "status": {"enum": ["OPEN", "RESOLVED"]},
                    },
                },
            },
            "questions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["question_id", "question", "status", "answer", "evidence_refs"],
                    "properties": {
                        "question_id": text,
                        "question": text,
                        "status": {"enum": ["OPEN", "ANSWERED"]},
                        "answer": {"type": ["string", "null"]},
                        "evidence_refs": refs,
                    },
                },
            },
        },
        "allOf": [
            {
                "if": {
                    "properties": {"review_status": {"const": "COMPLETED"}},
                    "required": ["review_status"],
                },
                "then": {"required": ["latest_wiki_read"]},
            }
        ],
    }
