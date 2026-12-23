"""CSRF issuing never returns an empty token when the stored one expires mid-request."""

import pytest

from app.core.csrf import csrf_token_matches, issue_csrf_token
from app.core.errors import ApiError


def _expire_before_reads(monkeypatch, fake_redis, times):
    """Drop the key between the refused SET NX and the read, as an expiry would."""
    remaining = [times]
    for name in ("get", "getex"):
        original = getattr(fake_redis, name)

        def read(key, *args, _original=original, **kwargs):
            if remaining[0]:
                remaining[0] -= 1
                fake_redis.delete(key)
            return _original(key, *args, **kwargs)

        monkeypatch.setattr(fake_redis, name, read)


@pytest.mark.parametrize("refresh", [False, True])
def test_expiry_between_set_and_read_issues_a_new_token(monkeypatch, fake_redis, refresh):
    fake_redis.set("csrf", "old", ex=60)
    _expire_before_reads(monkeypatch, fake_redis, 1)
    token = issue_csrf_token("csrf", ttl=60, refresh=refresh)
    assert token and token != "old"
    assert csrf_token_matches("csrf", token)


def test_repeated_races_fail_instead_of_returning_nothing(monkeypatch, fake_redis):
    monkeypatch.setattr(fake_redis, "set", lambda *args, **kwargs: None)
    with pytest.raises(ApiError) as caught:
        issue_csrf_token("csrf", ttl=60)
    assert (caught.value.status_code, caught.value.code) == (503, "CSRF_UNAVAILABLE")


def test_only_refresh_restarts_the_ttl_and_both_keep_the_value(fake_redis):
    fake_redis.set("csrf", "kept", ex=5)
    assert issue_csrf_token("csrf", ttl=600) == "kept"
    assert fake_redis.ttl("csrf") <= 5
    assert issue_csrf_token("csrf", ttl=600, refresh=True) == "kept"
    assert fake_redis.ttl("csrf") > 500


def test_missing_wrong_and_non_ascii_tokens_do_not_match(fake_redis):
    assert not csrf_token_matches("csrf", "")
    assert not csrf_token_matches("csrf", "x")
    fake_redis.set("csrf", "known")
    assert not csrf_token_matches("csrf", "")
    assert not csrf_token_matches("csrf", "비밀값")
    assert csrf_token_matches("csrf", "known")
