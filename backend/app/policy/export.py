"""Regenerate docs/editorial-policy.md from the policy module."""

from pathlib import Path

from app.policy.editorial import policy_markdown

DOC_PATH = Path(__file__).resolve().parents[3] / "docs" / "editorial-policy.md"

if __name__ == "__main__":
    DOC_PATH.write_text(policy_markdown(), encoding="utf-8")
    print(DOC_PATH)
