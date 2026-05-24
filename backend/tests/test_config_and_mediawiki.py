from unittest.mock import MagicMock

import pytest

from config import Settings
from mediawiki_client import PageConflictError, _resolve_title


def test_settings_mediawiki_mock_when_placeholder():
    s = Settings(
        MW_SITE_URL="https://your-wiki-site.com/w/",
        MW_BOT_USERNAME="bot",
        MW_BOT_PASSWORD="pass",
        MOCK_MODE=False,
    )
    assert s.is_mediawiki_mock is True


def test_settings_mediawiki_mock_explicit():
    s = Settings(
        MW_SITE_URL="https://real-wiki.example.com/w/",
        MW_BOT_USERNAME="RealBot",
        MW_BOT_PASSWORD="secret",
        MOCK_MODE=True,
    )
    assert s.is_mediawiki_mock is True


def test_validate_conflict_policy_rejects_invalid():
    with pytest.raises(ValueError):
        Settings(PAGE_CONFLICT_POLICY="invalid")


def _mock_site(pages: dict[str, MagicMock]) -> MagicMock:
    site = MagicMock()
    site.pages = pages
    return site


def test_resolve_title_no_conflict():
    page = MagicMock()
    page.exists = False
    site = _mock_site({"새문서": page})
    title, text = _resolve_title(site, "새문서", "{{틀|a=1}}")
    assert title == "새문서"
    assert text == "{{틀|a=1}}"


def test_resolve_title_reject_on_conflict(monkeypatch):
    monkeypatch.setattr("mediawiki_client.settings.PAGE_CONFLICT_POLICY", "reject")
    page = MagicMock()
    page.exists = True
    site = _mock_site({"기존문서": page})
    with pytest.raises(PageConflictError):
        _resolve_title(site, "기존문서", "{{틀|a=1}}")


def test_resolve_title_suffix_on_conflict(monkeypatch):
    monkeypatch.setattr("mediawiki_client.settings.PAGE_CONFLICT_POLICY", "suffix")
    existing = MagicMock()
    existing.exists = True
    free = MagicMock()
    free.exists = False
    site = _mock_site({"문서": existing, "문서 (2)": free})
    title, _ = _resolve_title(site, "문서", "{{틀}}")
    assert title == "문서 (2)"
