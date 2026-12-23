"""One renewable MediaWiki cookie set per OAuth connection, never a password."""

import json
import secrets

from redis.exceptions import WatchError

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.core.hashing import sha256_text
from app.core.redis import get_redis
from app.mcp_server.auth.sessions import WikiSessionRejected, live_wiki_groups


def _key(session_id):
    return keys.plugin_oauth_wiki_session(sha256_text(session_id))


def create(client_id, username, cookies, *, scopes=None, redirect_uri=None):
    session_id = secrets.token_urlsafe(32)
    get_redis().setex(
        _key(session_id),
        settings.PLUGIN_REFRESH_TOKEN_TTL_SEC,
        json.dumps(
            {
                "client_id": client_id,
                "username": username,
                "wiki_cookies": cookies,
                "authorized_scopes": scopes,
                "redirect_uri": redirect_uri,
            }
        ),
    )
    return session_id


def _bound(payload, stored, client_id=None):
    if (
        not stored
        or stored.get("username") != payload["wiki_username"]
        or stored.get("client_id") != client_id
    ):
        raise WikiSessionRejected("OAuth 연결 세션이 만료되었거나 해제되었습니다.")
    return stored


def resolve(payload, client_id):
    session_id = payload.get("wiki_session_id")
    if not session_id:
        return {"username": payload["wiki_username"], "wiki_cookies": dict(payload["wiki_cookies"])}
    raw = get_redis().get(_key(session_id))
    return _bound(payload, json.loads(raw) if raw else None, client_id)


def validate(payload, client_id):
    return verify(payload, client_id)[0]


def verify(payload, client_id):
    """Return the connection session and its live Wiki groups (None if the wiki is down).

    Persist renewed cookies with CAS; a stale response cannot overwrite a newer set.
    """
    session_id = payload.get("wiki_session_id")
    if not session_id:
        session = resolve(payload, client_id)
        return session, live_wiki_groups(session["username"], session["wiki_cookies"])
    client = get_redis()
    for _ in range(5):
        with client.pipeline() as pipe:
            try:
                pipe.watch(_key(session_id))
                raw = pipe.get(_key(session_id))
                session = _bound(payload, json.loads(raw) if raw else None, client_id)
                cookies = dict(session["wiki_cookies"])
                groups = live_wiki_groups(session["username"], cookies)
                if cookies == session["wiki_cookies"]:
                    return session, groups
                session["wiki_cookies"] = cookies
                pipe.multi()
                pipe.set(_key(session_id), json.dumps(session), xx=True, keepttl=True)
                if pipe.execute()[0]:
                    return session, groups
            except WatchError:
                continue
    raise ApiError(503, "OAUTH_SESSION_BUSY", "연결 세션 갱신 중입니다. 잠시 후 다시 시도하세요.")


def extend(session_id):
    if not get_redis().expire(_key(session_id), settings.PLUGIN_REFRESH_TOKEN_TTL_SEC):
        raise WikiSessionRejected("OAuth 연결 세션이 만료되었거나 해제되었습니다.")


def revoke(payload):
    if payload.get("wiki_session_id"):
        get_redis().delete(_key(payload["wiki_session_id"]))
