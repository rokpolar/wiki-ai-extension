"""Redis key registry. Build all application keys here under ai_extension:, grouped by session,
cache, ratelimit and plugin.
"""

from __future__ import annotations

NAMESPACE = "ai_extension"


def _key(*parts: object) -> str:
    return ":".join((NAMESPACE, *(str(part) for part in parts)))


# Authentication sessions.


def session(sid: str) -> str:
    return _key("session", sid)


def user_groups_cache(username: str) -> str:
    return _key("session", "groups", username)


# Wiki metadata cache.


def templatedata(template_name: str) -> str:
    return _key("cache", "templatedata", template_name)


TEMPLATE_LIST_CACHE = _key("cache", "template_list")


# Rate limits.


def rate_limit(bucket: str) -> str:
    return _key("ratelimit", bucket)


# ─── ChatGPT MCP plugin OAuth ───────────────────────────────────────────────


def plugin_oauth_client(client_id_hash: str) -> str:
    return _key("plugin", "oauth", "client", client_id_hash)


# Registered OAuth clients: sorted set scored by expiry, used to enforce the total count limit.
PLUGIN_OAUTH_CLIENT_INDEX = _key("plugin", "oauth", "clients")


def plugin_oauth_transaction(transaction_hash: str) -> str:
    return _key("plugin", "oauth", "transaction", transaction_hash)


def plugin_oauth_code(code_hash: str) -> str:
    return _key("plugin", "oauth", "code", code_hash)


def plugin_oauth_access(token_hash: str) -> str:
    return _key("plugin", "oauth", "access", token_hash)


def plugin_oauth_refresh(token_hash: str) -> str:
    return _key("plugin", "oauth", "refresh", token_hash)


def plugin_oauth_wiki_session(session_hash: str) -> str:
    return _key("plugin", "oauth", "wiki_session", session_hash)
