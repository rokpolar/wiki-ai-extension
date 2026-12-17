"""Low-level requests client for the MediaWiki Action API, shared by clientlogin/userinfo and
registration userrights operations. Request formatversion=2 to preserve boolean fields such
as anon.
"""

from __future__ import annotations

import requests

from app.integrations.http import build_session
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.urls import api_url

DEFAULT_TIMEOUT_SEC = 15


class WikiApi:
    """Wrap api.php calls; accumulate cookies in this instance's requests.Session."""

    def __init__(
        self,
        *,
        cookies: dict | None = None,
        session: requests.Session | None = None,
        timeout: float = DEFAULT_TIMEOUT_SEC,
    ):
        self.session = session or build_session()
        if cookies:
            self.session.cookies.update(cookies)
        self.timeout = timeout
        self.url = api_url()

    def _request(self, method: str, params: dict) -> dict:
        params = {"format": "json", "formatversion": "2", **params}
        try:
            if method == "POST":
                response = self.session.post(self.url, data=params, timeout=self.timeout)
            else:
                response = self.session.get(self.url, params=params, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise WikiUnavailableError(f"위키 서버에 연결할 수 없습니다: {exc}") from exc
        except ValueError as exc:
            raise WikiUnavailableError(f"위키 API 응답이 JSON이 아닙니다: {exc}") from exc

        if not isinstance(payload, dict):
            raise WikiUnavailableError("위키 API 응답이 JSON 객체가 아닙니다.")
        if error := payload.get("error"):
            code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
            info = error.get("info", "") if isinstance(error, dict) else str(error)
            raise WikiApiError(f"위키 API 오류 {code}: {info}", code=code)
        return payload

    def get(self, **params) -> dict:
        return self._request("GET", params)

    def post(self, **params) -> dict:
        return self._request("POST", params)

    def token(self, token_type: str) -> str:
        payload = self.get(action="query", meta="tokens", type=token_type)
        token = payload.get("query", {}).get("tokens", {}).get(f"{token_type}token")
        if not token:
            raise WikiApiError(f"위키 {token_type} 토큰을 받지 못했습니다.")
        return token

    def cookies(self) -> dict:
        return requests.utils.dict_from_cookiejar(self.session.cookies)

    def userinfo(self, *props: str) -> dict:
        """Return userinfo with the requested uiprop fields, including blockinfo when requested."""
        params = {"action": "query", "meta": "userinfo"}
        if props:
            params["uiprop"] = "|".join(props)
        return self.get(**params).get("query", {}).get("userinfo", {})


def is_logged_in(userinfo: dict) -> bool:
    """Determine whether userinfo identifies a logged-in, non-anonymous user."""
    return (
        not userinfo.get("anon") and int(userinfo.get("id") or 0) > 0 and bool(userinfo.get("name"))
    )
