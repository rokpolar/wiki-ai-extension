"""Runtime settings for the Build Studio backend."""
from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional, Union

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent  # prototypes/build-studio/backend
STUDIO_ROOT = BACKEND_DIR.parent  # prototypes/build-studio
SEED_PATH = BACKEND_DIR / "data" / "sffwiki_seed.json"


IPNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


def parse_networks(value: str) -> tuple[IPNetwork, ...]:
    return tuple(ipaddress.ip_network(item.strip()) for item in value.split(",") if item.strip())


class StudioSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    STUDIO_STORAGE_BACKEND: Literal["sqlite", "redis"] = "sqlite"
    # Relative paths resolve against prototypes/build-studio/ (NOT the cwd).
    STUDIO_DB_PATH: str = "backend/data/studio_builds.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    SFFWIKI_FILTER_API_URL: Optional[str] = None
    # When configured, page verification requires a successful MediaWiki lookup.
    SFFWIKI_MEDIAWIKI_API_URL: Optional[str] = None
    STUDIO_JOBS_DIR: Path = BACKEND_DIR / "data" / "jobs"
    STUDIO_APPROVAL_PREVIEW_TIMEOUT_SEC: float = Field(default=20, ge=0, allow_inf_nan=False)
    STUDIO_SUBMISSIONS_DIR: str = "backend/data/submissions"
    STUDIO_MAX_UPLOAD_BYTES: int = 15 * 1024 * 1024
    STUDIO_UPLOAD_RATE_LIMIT_PER_MIN: int = 10
    STUDIO_R2_ACCOUNT: str = ""
    STUDIO_R2_ENDPOINT_URL: str = ""
    STUDIO_R2_BUCKET: str = ""
    STUDIO_R2_PUBLIC_URL: str = "https://models.sffwiki.org"
    STUDIO_ADMIN_TOKEN: Optional[str] = None
    # Community GLB uploads require an approved SFFWiki login (fail closed by default).
    STUDIO_REQUIRE_AUTH: bool = True
    # MediaWiki API used to verify browser sessions; falls back to SFFWIKI_MEDIAWIKI_API_URL.
    SFFWIKI_AUTH_API_URL: Optional[str] = None
    # Public wiki base URL used for login/signup links (default https://sffwiki.org).
    SFFWIKI_SITE_URL: Optional[str] = None
    # Internal token for non-admin MCP submissions made on behalf of a wiki account.
    STUDIO_SERVICE_TOKEN: Optional[str] = None
    SFFWIKI_CACHE_TTL_SEC: int = 300
    # How long the last good copy of a product group may replace one the Filter API fails to return.
    STUDIO_CATALOG_MAX_STALE_SEC: int = Field(default=6 * 3600, ge=0)
    STUDIO_APPEARANCE_LLM_ENABLED: bool = False
    STUDIO_APPEARANCE_LLM_MODEL: str = "gemini-2.5-flash-lite"
    GEMINI_API_KEY: Optional[str] = None
    STUDIO_BUILD_RATE_LIMIT_PER_MIN: int = 30
    # Blender renders requested by non-admin members (per account and per IP).
    STUDIO_RENDER_RATE_LIMIT_PER_MIN: int = 6
    # Renders waiting for the worker, including the one in progress; further requests get 429.
    STUDIO_RENDER_MAX_QUEUED: int = Field(default=16, ge=1)
    # Requests that may block until their render is done; others get the queued job id right away.
    STUDIO_RENDER_WAIT_SLOTS: int = Field(default=4, ge=1)
    # No new job is written when the jobs volume has less free space than this.
    STUDIO_JOBS_MIN_FREE_MB: int = Field(default=512, ge=0)
    # Approvals that may optimize, preview and upload a model at the same time.
    STUDIO_REVIEW_WORK_SLOTS: int = Field(default=2, ge=1)
    # Let /readyz fail while the Blender worker is not running. Off by default because the worker is
    # an optional part of the deployment; its state is reported either way.
    STUDIO_READYZ_REQUIRE_RENDERER: bool = False
    # Non-GLB modeling files (.blend/.fbx/.obj/.stl/.ply/.gltf) converted by the renderer worker.
    STUDIO_MAX_CONVERT_BYTES: int = 30 * 1024 * 1024
    STUDIO_CONVERT_TIMEOUT_SEC: float = Field(default=45.0, ge=1, le=170, allow_inf_nan=False)
    STUDIO_LIKE_RATE_LIMIT_PER_MIN: int = 40
    STUDIO_WIKI_RATE_LIMIT_PER_MIN: int = 60
    STUDIO_READ_RATE_LIMIT_PER_MIN: int = 120
    # Wrong admin tokens per IP; a correct token is never limited.
    STUDIO_ADMIN_FAILURE_RATE_LIMIT_PER_MIN: int = Field(default=10, ge=1)
    # Reverse proxies whose X-Real-IP is believed (comma-separated IPs or CIDRs), besides loopback and
    # the Docker bridge gateway.
    STUDIO_TRUSTED_PROXY_CIDRS: str = ""
    # Cap uncached cookie lookups on /me per IP to prevent random-cookie upstream amplification.
    STUDIO_AUTH_MISS_RATE_LIMIT_PER_MIN: int = 15
    # Personal access tokens (User API).
    STUDIO_PAT_MAX_PER_USER: int = Field(default=10, ge=1)
    STUDIO_PAT_MAX_TTL_DAYS: int = Field(default=365, ge=1)
    STUDIO_PAT_DEFAULT_TTL_DAYS: int = Field(default=90, ge=1)
    STUDIO_VALIDATE_RATE_LIMIT_PER_MIN: int = Field(default=30, ge=1)
    # Logged-out browsers may submit .glb files to the review queue only (never published, never drafts).
    STUDIO_ALLOW_ANON_SUBMISSIONS: bool = True
    # Per IP; an hour covers one full PC build (7-9 parts) plus retries.
    STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_HOUR: int = Field(default=10, ge=1)
    STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_DAY: int = Field(default=20, ge=1)
    # Global cap on unreviewed anonymous submissions, so many IPs together cannot flood the queue or disk.
    STUDIO_ANON_MAX_PENDING_TOTAL: int = Field(default=100, ge=1)
    STUDIO_ENABLE_DOCS: bool = False
    STUDIO_MAX_PAYLOAD_BYTES: int = 65536
    # Directory of the built frontend (vite dist). Unset = API only.
    STUDIO_STATIC_DIR: Optional[str] = None
    STUDIO_CORS_ORIGINS: str = (
        "http://127.0.0.1:5178,http://localhost:5178,"
        "http://127.0.0.1:4178,http://localhost:4178"
    )

    @field_validator("STUDIO_TRUSTED_PROXY_CIDRS")
    @classmethod
    def check_proxies(cls, value: str) -> str:
        if any(network.prefixlen == 0 for network in parse_networks(value)):
            raise ValueError("STUDIO_TRUSTED_PROXY_CIDRS must not trust every address")
        return value

    @model_validator(mode="after")
    def check_r2(self):
        if bool(self.STUDIO_R2_ACCOUNT) != bool(self.STUDIO_R2_BUCKET):
            raise ValueError("Configure both STUDIO_R2_ACCOUNT and STUDIO_R2_BUCKET")
        return self

    @property
    def cors_origins(self) -> list[str]:
        raw = self.STUDIO_CORS_ORIGINS.strip()
        if raw == "*":
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]

    @property
    def trusted_proxies(self) -> tuple[IPNetwork, ...]:
        return parse_networks(self.STUDIO_TRUSTED_PROXY_CIDRS)

    @property
    def submissions_dir(self) -> Path:
        return (STUDIO_ROOT / Path(self.STUDIO_SUBMISSIONS_DIR).expanduser()).resolve()

    @property
    def db_path(self) -> Path:
        p = Path(self.STUDIO_DB_PATH).expanduser()
        return p if p.is_absolute() else (STUDIO_ROOT / p)


@lru_cache
def get_settings() -> StudioSettings:
    return StudioSettings()
