"""docs/editorial-policy.md를 정책 모듈에서 다시 만든다."""

from pathlib import Path

from app.policy.editorial import policy_markdown

DOC_PATH = Path(__file__).resolve().parents[3] / "docs" / "editorial-policy.md"

if __name__ == "__main__":
    DOC_PATH.write_text(policy_markdown(), encoding="utf-8")
    print(DOC_PATH)
