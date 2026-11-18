"""The wiki API client turns any response that is not a JSON object into a handled error."""

import pytest

from app.integrations.mediawiki import api as wiki_api
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


@pytest.mark.parametrize("payload", [[], "text", None, 3])
def test_a_non_object_response_is_wiki_unavailable(monkeypatch, payload):
    client = wiki_api.WikiApi(cookies={}, timeout=5)
    monkeypatch.setattr(client.session, "get", lambda *a, **kw: Response(payload))
    with pytest.raises(WikiUnavailableError):
        client.get(action="query")


def test_an_error_that_is_not_an_object_is_still_an_api_error(monkeypatch):
    client = wiki_api.WikiApi(cookies={}, timeout=5)
    monkeypatch.setattr(client.session, "get", lambda *a, **kw: Response({"error": "broken"}))
    with pytest.raises(WikiApiError) as caught:
        client.get(action="query")
    assert caught.value.code == "unknown" and "broken" in str(caught.value)
