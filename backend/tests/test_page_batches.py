from types import SimpleNamespace

import pytest

from app.integrations.mediawiki import pages
from app.integrations.mediawiki.errors import WikiApiError


def test_batch_reads_normalized_titles_empty_content_and_missing_pages(monkeypatch):
    calls = []

    def get(**kwargs):
        calls.append(kwargs)
        return {
            "query": {
                "normalized": [{"from": "brand_x", "to": "Brand x"}],
                "pages": [
                    {"title": "Brand x", "revisions": [{"slots": {"main": {"content": "body"}}}]},
                    {"title": "Empty", "revisions": [{"slots": {"main": {"content": ""}}}]},
                    {"title": "Missing", "missing": True},
                ],
            }
        }

    monkeypatch.setattr(pages, "WikiApi", lambda: SimpleNamespace(post=get))
    assert pages.get_pages_wikitext(["brand_x", "Empty", "Missing"]) == {
        "brand_x": "body",
        "Empty": "",
        "Missing": None,
    }
    assert len(calls) == 1 and calls[0]["rvslots"] == "main"


@pytest.mark.parametrize(
    "payload",
    [{"query": {"pages": []}}, {"query": {"pages": [{"title": "Hidden", "revisions": []}]}}],
)
def test_absent_or_suppressed_content_is_not_a_missing_page(monkeypatch, payload):
    monkeypatch.setattr(pages, "WikiApi", lambda: SimpleNamespace(post=lambda **kw: payload))
    with pytest.raises(WikiApiError, match="본문"):
        pages.get_pages_wikitext(["Hidden"])


def test_incomplete_batch_preserves_readable_pages(monkeypatch):
    payload = {
        "query": {
            "pages": [
                {"title": "Good", "revisions": [{"slots": {"main": {"content": "retained"}}}]},
                {"title": "Hidden", "revisions": []},
            ]
        }
    }
    monkeypatch.setattr(pages, "WikiApi", lambda: SimpleNamespace(post=lambda **kw: payload))
    with pytest.raises(pages.PageBatchError) as error:
        pages.get_pages_wikitext(["Good", "Hidden"])
    assert error.value.partial == {"Good": "retained"}
