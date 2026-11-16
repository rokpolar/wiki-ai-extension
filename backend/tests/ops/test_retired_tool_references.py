"""Retired MCP names must never be advertised by application string literals."""

import ast
import re
from pathlib import Path

import pytest

RETIRED_TOOLS = frozenset(
    {
        "create_wiki_page",
        "update_wiki_page",
        "get_wiki_product",
        "extract_product_for_template",
        "review_image_candidate_rights",
        "get_photo_backfill",
        "normalize_product_record",
        "get_product_draft_status",
        "dry_run_infobox_migration",
        "prepare_product",
        "submit_product",
        "get_product_submission",
        "save_product_record",
        "complete_product_draft",
        "get_single_product_workflow",
        "check_product_record",
        "list_product_candidates",
        "start_source_extraction",
        "get_source_extraction",
        "bulk_extract_products",
        "read_dcinside_post",
        "preview_wiki_draft",
        "revalidate_wiki_draft",
        "publish_wiki_draft",
        "create_publish_preapproval",
        "upload_wiki_images",
        "review_image_use",
        "revoke_upload_preapproval",
        "retry_image_job",
        "install_hdd_template",
        "get_templatedata_proposal",
        "save_wiki_draft",
        "find_matching_product_page",
        "image_pipeline_metrics",
        "list_orphan_uploads",
    }
)
PATTERN = re.compile(r"\b(?:" + "|".join(sorted(RETIRED_TOOLS)) + r")\b")


def references(source, path):
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    failures, historical = [], []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        for match in PATTERN.finditer(node.value):
            parent = parents.get(node)
            assignment = parents.get(parent)
            # Only this exact set member reads historical logs; no file-wide exceptions.
            if (
                path == "cli/request_report.py"
                and node.value == "submit_product"
                and isinstance(parent, ast.Set)
                and isinstance(assignment, ast.Assign)
                and len(assignment.targets) == 1
                and isinstance(assignment.targets[0], ast.Name)
                and assignment.targets[0].id == "_SETTLED_TOOLS"
            ):
                historical.append(match[0])
            else:
                failures.append(f"{path}:{node.lineno}: {match[0]}")
    return failures, historical


def test_application_strings_do_not_advertise_retired_tools():
    root = Path(__file__).parents[2] / "app"
    files = sorted(root.rglob("*.py"))
    assert root / "mcp_server/main.py" in files
    assert root / "mcp_server/instructions.py" in files
    assert len(RETIRED_TOOLS) == 35
    failures, historical = [], []
    for path in files:
        found, allowed = references(path.read_text(), path.relative_to(root).as_posix())
        failures.extend(found)
        historical.extend(allowed)
    assert not failures, "\n".join(failures)
    assert historical == ["submit_product"]


@pytest.mark.parametrize(
    "source",
    [
        'response = {"next_action": "check_product_record"}',
        'response = {"next_actions": ["save_wiki_draft"]}',
        'INSTRUCTIONS = "Call prepare_product then submit_product"',
        'def tool():\n    """Use publish_wiki_draft to finish."""',
        '_SETTLED_TOOLS = {"submit_product"}',
    ],
)
def test_guard_covers_actions_instructions_and_docstrings(source):
    assert references(source, "plugin/main.py")[0]


def test_log_exception_cannot_hide_new_advice_or_docstrings():
    source = '_SETTLED_TOOLS = {"submit_product"}\nnext_action = "submit_product"\n'
    failures, historical = references(source, "cli/request_report.py")
    assert historical == ["submit_product"]
    assert failures == ["cli/request_report.py:2: submit_product"]
