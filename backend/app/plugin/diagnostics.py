"""플러그인이 실제로 로드한 도구와 정책 버전.

GitHub에 커밋이 있다는 사실과 이 프로세스에 로드된 코드는 다를 수 있다.
build_commit은 배포할 때 PLUGIN_BUILD_COMMIT을 넣지 않으면 unknown이다.
"""

from __future__ import annotations

import hashlib
import json
import os

from app.core.versions import (
    EDITORIAL_POLICY_VERSION,
    PRODUCT_SCHEMA_VERSION,
    SERVER_VERSION,
    WEB_DOCUMENT_CONTRACT_VERSION,
)

REQUIRED_AUTOMATION_TOOLS = ["prepare_product", "submit_product", "get_product_submission"]


def capability_preflight(
    diagnostics,
    identity,
    *,
    client_tools=None,
    expected_hash="",
    scopes=(),
    mode="",
    draft_backend="",
    execution_path="automation",
):
    """Client inventory is reported evidence; only actual probes establish callability."""
    from app.plugin.document_pipeline import REQUIRED_TOOLS

    required = REQUIRED_TOOLS if execution_path == "web" else REQUIRED_AUTOMATION_TOOLS
    missing = sorted(set(required) - set(client_tools or []))
    errors = []
    if client_tools is None:
        errors.append("client_tool_inventory_required")
    elif missing or (expected_hash and expected_hash != diagnostics["tool_contract_hash"]):
        errors.append("tool_definition_mismatch")
    if "wiki:write" not in scopes:
        errors.append("insufficient_scope")
    if mode not in {"draft", "publish"} or (
        execution_path != "web" and draft_backend not in {"legacy", "mediawiki"}
    ):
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
                "source_extraction": ["start_source_extraction", "get_source_extraction"],
                "wiki_product": ["get_wiki_product"],
            }.items()
        },
        "inventory_evidence": "client_reported" if client_tools is not None else "not_provided",
        "callability_verified": False,
        "tool_contract_hash": diagnostics["tool_contract_hash"],
        "account_id": identity["account_id"],
        "wiki_id": identity["wiki_id"],
        "mode": mode,
        "draft_backend": draft_backend,
        "visibility": "public"
        if draft_backend == "mediawiki" or execution_path == "web" and mode == "publish"
        else "private",
        "next_actions": [
            "Refresh tool definitions; reconnect SFFWiki with wiki:read and wiki:write if definitions/scopes remain stale. Do not start product work until actual capability_probe calls succeed."
        ]
        if errors
        else [
            "Call prepare_document, validate_document, submit_document and get_document_submission with capability_probe=true; confirm the same account, wiki, mode and tool_contract_hash."
            if execution_path == "web"
            else "Call prepare_product and submit_product with capability_probe=true; confirm the same account, mode, backend and tool_contract_hash."
        ],
    }


def build_commit() -> str:
    commit = os.environ.get("PLUGIN_BUILD_COMMIT", "").strip()
    return commit or "unknown"


def tool_schema_version(tool_names: list[str]) -> str:
    """등록된 도구 이름만으로 만든 짧은 해시. 설명 문장이 바뀌어도 이름은 같다."""
    payload = "\n".join(sorted(tool_names)).encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def runtime_diagnostics(tool_names: list[str], contracts: list[dict] | None = None) -> dict:
    return {
        "server_version": SERVER_VERSION,
        "build_commit": build_commit(),
        "tool_schema_version": tool_schema_version(tool_names),
        "tool_contract_hash": hashlib.sha256(
            json.dumps(
                sorted(contracts or [], key=lambda item: item["name"]),
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest(),
        "editorial_policy_version": EDITORIAL_POLICY_VERSION,
        "product_schema_version": PRODUCT_SCHEMA_VERSION,
        "web_document_contract_version": WEB_DOCUMENT_CONTRACT_VERSION,
        "tools": sorted(tool_names),
    }
