"""URL 발견 도메인 필터 테스트."""

from app.bot.discover import _domain_matches


def test_domain_matches_subdomain():
    assert _domain_matches("https://ark.intel.com/foo", ["intel.com"])
    assert not _domain_matches("https://evil-intel.com/foo", ["intel.com"])
