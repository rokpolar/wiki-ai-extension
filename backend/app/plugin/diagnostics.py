"""플러그인이 실제로 로드한 도구와 정책 버전.

GitHub에 커밋이 있다는 사실과 이 프로세스에 로드된 코드는 다를 수 있다.
build_commit은 배포할 때 PLUGIN_BUILD_COMMIT을 넣지 않으면 unknown이다.
"""

from __future__ import annotations

import hashlib
import json
import os

EDITORIAL_POLICY_VERSION = "2026-10-12.2"
PRODUCT_SCHEMA_VERSION = "2026-10-12.1"
SERVER_VERSION = "0.4.1"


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
        "tools": sorted(tool_names),
    }
