"""Shared policy drafts test support."""

from __future__ import annotations

from mcp.server.elicitation import AcceptedElicitation

import app.mcp_server.tools.wiki_read as _deps_mcp_server_tools_wiki_read
from app.drafts import publish as publication
from app.drafts import service as drafts
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server.main import mcp
from tests.draft_helpers import save_private_draft
from tests.support.fake_wiki import make_support_policy_drafts_wiki
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.tool_dependencies import patch_tool_dependency

INFOBOX = "{{Case\n|이름=FormD T1 V2.1\n|제조사=FormD\n}}\n"


def _codes(result: dict, bucket: str = "errors") -> set[str]:
    return {item["code"] for item in result[bucket]}


_Wiki = make_support_policy_drafts_wiki(PageSnapshot)


def _draft_env(monkeypatch, wiki: _Wiki):
    from app.integrations.mediawiki import revisions

    _stub_tool_auth(monkeypatch)
    patch_tool_dependency(
        monkeypatch, "get_template_data", lambda name: {"params": {"이름": {}, "사진": {}}}
    )
    from app.drafts import saving
    from app.products import wiki_inputs

    monkeypatch.setattr(wiki_inputs, "is_template_allowed", lambda name: True)
    monkeypatch.setattr(
        saving, "get_template_data", _deps_mcp_server_tools_wiki_read.get_template_data
    )
    patch_tool_dependency(monkeypatch, "get_page_snapshot", wiki.snapshot)
    for module in (drafts, saving):
        monkeypatch.setattr(module, "get_page_snapshot", wiki.snapshot)
    monkeypatch.setattr(drafts, "create_page", wiki.create)
    monkeypatch.setattr(
        revisions,
        "find_published_revision",
        lambda draft, attempt, **kw: wiki.page
        if wiki.saved and wiki.page.wikitext == draft["wikitext"]
        else None,
    )


def _fn(name):
    return tool_definition(mcp, name).fn


def _allow_publish():
    return AcceptedElicitation(data=publication.PublishConsent(decision="publish"))


class _Ctx:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    async def elicit(self, message, schema):
        if self.error:
            raise self.error
        return self.result


def _new_draft():
    return save_private_draft(
        page_title="FormD T1 V2.1",
        mode="new",
        template_name="Case",
        fields={"이름": "FormD T1 V2.1"},
        body_wikitext="== 개요 ==\n2.1판이다. 측판이 바뀌었다.",
    )
