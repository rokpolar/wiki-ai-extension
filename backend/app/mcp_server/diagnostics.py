"""Report tools and policy versions actually loaded in this process. A GitHub commit does not
prove deployed code. build_commit is unknown unless deployment sets PLUGIN_BUILD_COMMIT.
"""

from __future__ import annotations

import hashlib
import json
import os

from app.core.hashing import sha256_text
from app.core.versions import (
    EDITORIAL_POLICY_VERSION,
    PRODUCT_SCHEMA_VERSION,
    SERVER_VERSION,
    WEB_DOCUMENT_CONTRACT_VERSION,
)


def capability_preflight(
    diagnostics,
    identity,
    *,
    client_tools=None,
    expected_hash="",
    scopes=(),
    mode="",
    execution_path="web",
):
    """Client inventory is reported evidence; only actual probes establish callability."""
    from app.documents.pipeline import REQUIRED_TOOLS

    required = REQUIRED_TOOLS
    missing = sorted(set(required) - set(client_tools or []))
    errors = []
    if client_tools is None:
        errors.append("client_tool_inventory_required")
    elif missing or (expected_hash and expected_hash != diagnostics["tool_contract_hash"]):
        errors.append("tool_definition_mismatch")
    if "wiki:write" not in scopes:
        errors.append("insufficient_scope")
    if mode not in {"draft", "publish"} or execution_path != "web":
        errors.append("execution_contract_required")
    return {
        "ready": not errors,
        "error_codes": errors,
        "required_tools": required,
        "execution_path": execution_path,
        **({"contract_version": WEB_DOCUMENT_CONTRACT_VERSION} if execution_path == "web" else {}),
        "missing_tools": missing if client_tools is not None else None,
        "optional_features": {
            feature: {
                "required_tools": names,
                "exposed": all(name in (client_tools or []) for name in names)
                if client_tools is not None
                else None,
            }
            for feature, names in {
                "wiki_product": ["get_wiki_product"],
            }.items()
        },
        "inventory_evidence": "client_reported" if client_tools is not None else "not_provided",
        "callability_verified": False,
        "tool_contract_hash": diagnostics["tool_contract_hash"],
        "account_id": identity["account_id"],
        "wiki_id": identity["wiki_id"],
        "mode": mode,
        "visibility": "public" if mode == "publish" else "private",
        "next_actions": [
            "Call prepare_document, validate_document, submit_document and get_document_submission with capability_probe=true; confirm the same account, wiki, mode and tool_contract_hash."
        ],
    }


def build_commit() -> str:
    commit = os.environ.get("PLUGIN_BUILD_COMMIT", "").strip()
    return commit or "unknown"


def tool_schema_version(tool_names: list[str]) -> str:
    """Hash registered tool names only; description changes do not affect this short version."""
    payload = "\n".join(sorted(tool_names)).encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def runtime_diagnostics(tool_names: list[str], contracts: list[dict] | None = None) -> dict:
    return {
        "server_version": SERVER_VERSION,
        "build_commit": build_commit(),
        "tool_schema_version": tool_schema_version(tool_names),
        "tool_contract_hash": sha256_text(
            json.dumps(
                sorted(contracts or [], key=lambda item: item["name"]),
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )
        ),
        "editorial_policy_version": EDITORIAL_POLICY_VERSION,
        "product_schema_version": PRODUCT_SCHEMA_VERSION,
        "web_document_contract_version": WEB_DOCUMENT_CONTRACT_VERSION,
        "tools": sorted(tool_names),
    }
