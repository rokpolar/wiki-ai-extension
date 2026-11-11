"""Stable account and wiki identity shared by transports."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DraftPrincipal:
    username: str
    wiki_id: str
    user_id: int
    account_id: str

    def profile(self) -> dict:
        return {
            "wiki_id": self.wiki_id,
            "user_id": self.user_id,
            "account_id": self.account_id,
            "connection_alias": None,
            "connection_alias_source": "not_provided_by_host",
        }
