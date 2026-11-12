import pytest

from tests.support.fake_wiki import (
    make_mcp_server_connection_aliases_do_not_change_authoritative_account_id,
)
from tests.support.plugin import _stub_tool_auth
from tests.support.policy_drafts import _fn
from tests.support.tool_dependencies import patch_tool_dependency


def test_connection_aliases_do_not_change_authoritative_account_id(monkeypatch):
    _stub_tool_auth(monkeypatch)
    info = {"id": 123, "name": "alice"}

    Api = make_mcp_server_connection_aliases_do_not_change_authoritative_account_id(info)

    patch_tool_dependency(monkeypatch, "WikiApi", Api)
    a = _fn("get_profile")()
    b = _fn("get_profile")()
    assert a["account_id"] == b["account_id"]
    assert a["user_id"] == 123 and a["connection_alias"] is None
    from app.mcp_server.diagnostics import SERVER_VERSION

    assert a["server_version"] == SERVER_VERSION and a["tool_contract_hash"]
    assert not any(key in a for key in ("token", "wiki_cookies", "password"))
    info["id"] = 456
    assert _fn("get_profile")()["account_id"] != a["account_id"]
    info["name"] = "bob"
    with pytest.raises(PermissionError):
        _fn("get_profile")()
