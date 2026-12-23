"""진단 로그 마스킹 정책 — 토큰 접두사, 이스케이프된 비밀 필드, 잘린 본문."""

import json
import time

import pytest

from app.core.redaction import (
    REDACTED,
    fingerprint,
    mask,
    masked_authorization,
    masked_pairs,
    masked_url,
    redact_text,
)

BODY = "Ab3-_xYz0123456789Ab3-_xYz0123456789Ab3-_xY"
TOKENS = [f"sff_{kind}_{BODY}" for kind in ("at", "rt", "code", "pat", "upl")]
# 접두사가 없어 필드 이름으로만 알아볼 수 있는 값. 따옴표와 역슬래시도 포함한다.
OPAQUE = 'opaque-head"mid\\tail\\'
FRAGMENTS = ("opaque-head", "mid", "tail")


def _nest(value, depth: int) -> str:
    """value를 JSON 문자열 안의 JSON 문자열로 depth번 감싼다."""
    text = json.dumps(value)
    for _ in range(depth):
        text = json.dumps({"text": text})
    return text


@pytest.mark.parametrize("token", TOKENS)
def test_prefixed_tokens_are_redacted_in_any_string(token):
    assert mask({"text": f"use {token}, then retry"}) == {"text": f"use {REDACTED}, then retry"}
    assert mask([token]) == [REDACTED]
    assert mask({token: 1}) == {REDACTED: 1}
    assert redact_text(f"Authorization: Bearer {token}\n") == f"Authorization: Bearer {REDACTED}\n"
    assert BODY not in str(masked_pairs([(token, ""), ("note", token)]))
    assert masked_url(f"https://a.test/up/{token}?x={token}#{token}").count(REDACTED) == 3


@pytest.mark.parametrize("token", TOKENS)
def test_direct_secret_keys_keep_the_fingerprint_of_the_original_token(token):
    assert mask({"token": token, "nested": [{"code": token}]}) == {
        "token": fingerprint(token),
        "nested": [{"code": fingerprint(token)}],
    }
    assert mask({"password": token}) == {"password": REDACTED}


@pytest.mark.parametrize("key", ["token", "access_token", "authorization", "secret", "password"])
@pytest.mark.parametrize("depth", [0, 1, 2, 3])
def test_secret_fields_are_redacted_at_every_nesting_level(depth, key):
    after = {"revision_id": 4321, "page_title": 'A "quoted" page'}
    text = _nest({"before": "kept", key: OPAQUE, **after}, depth)
    redacted = redact_text(text)
    assert not any(fragment in redacted for fragment in FRAGMENTS)
    # 바깥 구조와 이웃 필드는 그대로여야 한다.
    assert redacted == _nest({"before": "kept", key: REDACTED, **after}, depth)


@pytest.mark.parametrize("depth", [0, 1, 2])
def test_no_cut_position_leaks_a_secret(depth):
    """어느 위치에서 잘려도 닫는 따옴표 유무와 관계없이 값이 남지 않는다."""
    text = _nest({"saved": True, "token": OPAQUE, "upload": TOKENS[-1]}, depth)
    for cut in range(len(text) + 1):
        redacted = redact_text(text[:cut])
        assert "opaque" not in redacted and "mid" not in redacted and "tail" not in redacted
        assert BODY[:1] not in redacted.replace(REDACTED, "")


def test_inner_json_cut_off_before_the_outer_string_closes():
    text = json.dumps({"text": '{"saved": true, "token": "opaque', "revision_id": 77})
    assert json.loads(redact_text(text)) == {
        "text": '{"saved": true, "token": "[redacted]"',
        "revision_id": 77,
    }


def test_pretty_printed_escaped_json_is_redacted():
    text = json.dumps({"text": '{\n  "token" :\n\t"opaque",\n  "saved": true\n}'})
    redacted = redact_text(text)
    assert "opaque" not in redacted
    assert json.loads(redacted)["text"].endswith('"saved": true\n}')


def test_non_secret_text_is_unchanged():
    payload = {
        "code": -32600,
        "outcome": "saved",
        "error_code": "edit_conflict",
        "revision_id": 4321,
        "page_title": "SFF token guide",
        "preparation_id": "prep_AbC-123",
        "tokens": "wiki tokens",
    }
    assert mask(payload) == payload
    for depth in range(3):
        text = _nest(payload, depth)
        assert redact_text(text) == text
        assert mask({"text": text}) == {"text": text}


def test_secret_url_parameter_inside_json_does_not_swallow_later_fields():
    for depth in range(3):
        text = _nest({"href": "https://a.test/?x=1&token=opaque", "revision_id": 9}, depth)
        assert redact_text(text) == text.replace("opaque", REDACTED)


def test_form_bodies_and_temporary_urls_stay_redacted():
    assert redact_text('username=a&password=ab"cd&x=1') == "username=a&password=[redacted]&x=1"
    assert redact_text("code=opaque") == "code=[redacted]"
    url = "https://files.oaiusercontent.com/f?sig=opaque"
    assert mask({"text": f"see {url} now"}) == {"text": f"see {REDACTED} now"}
    assert "opaque" not in redact_text(_nest({"href": url}, 2))


def test_authorization_without_a_scheme_is_fingerprinted():
    assert masked_authorization(TOKENS[0]) == {"scheme": "", "credential": fingerprint(TOKENS[0])}
    assert masked_authorization("Bearer") == {"scheme": "Bearer"}
    assert masked_authorization(f"Bearer {TOKENS[0]}") == {
        "scheme": "Bearer",
        "credential": fingerprint(TOKENS[0]),
    }


@pytest.mark.parametrize(
    "unit", ["\\", '\\"', '"token":', '"token":"', '"token":\\', "?token=", "?token=\\", "sff_at_"]
)
def test_hostile_bodies_are_redacted_in_bounded_time(unit):
    text = (unit * 16384)[:16384]
    started = time.perf_counter()
    redact_text(text)
    redact_text('"token":"' + text)
    redact_text("?token=" + text)
    assert time.perf_counter() - started < 2
