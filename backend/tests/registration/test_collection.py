"""Shared gallery-list parsing used by registration discovery."""

from __future__ import annotations

from pathlib import Path

from app.integrations.dcinside.listing import parse_gallery_list

LIST_HTML = (Path(__file__).parents[1] / "fixtures" / "collection" / "sff_list.html").read_text()


def test_list_parser_ignores_notice_ad_and_sidebar():
    posts = parse_gallery_list(LIST_HTML)
    assert [post.post_no for post in posts] == [301, 302, 303, 250]
    assert posts[0].subject == "완성"
    assert posts[0].posted_at == "2026-09-30 10:00:00"
