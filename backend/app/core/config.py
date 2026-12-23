from ipaddress import ip_network
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Load application settings from environment variables and .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Shared Redis for application data and sessions.
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_CONNECT_TIMEOUT_SEC: float = Field(default=3.0, gt=0, le=30)
    REDIS_SOCKET_TIMEOUT_SEC: float = Field(default=5.0, gt=0, le=60)

    # Server-side Wiki API URL; this may be an internal Docker address.
    MW_SITE_URL: str = ""
    # Public Wiki URL for browser links and the clientlogin return URL.
    MW_PUBLIC_URL: str = ""

    MAX_IMAGE_SIZE_BYTES: int = 10 * 1024 * 1024

    # External page fetches.
    HTTP_FETCH_TIMEOUT: int = 15
    HTTP_MAX_RESPONSE_BYTES: int = 5 * 1024 * 1024

    # The browser workspace is served at the root of this origin.
    WEB_PUBLIC_URL: str = ""

    @field_validator("WEB_PUBLIC_URL")
    @classmethod
    def validate_web_origin(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return ""
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("WEB_PUBLIC_URL must be an HTTP(S) origin without a path")
        return value

    # Reverse proxies whose X-Real-IP is believed, as comma-separated IPs or CIDRs. Loopback is
    # always trusted; private ranges are not, because other containers live there too.
    TRUSTED_PROXY_CIDRS: str = ""

    @field_validator("TRUSTED_PROXY_CIDRS")
    @classmethod
    def validate_trusted_proxies(cls, value: str) -> str:
        entries = [entry.strip() for entry in value.split(",") if entry.strip()]
        for entry in entries:
            # Strict parsing rejects 172.18.0.1/16, which would trust more than it appears to.
            ip_network(entry)
        return ",".join(entries)

    # ChatGPT MCP plugin — dedicated public origin is recommended so OAuth discovery
    # can live at the origin root without conflicting with the main wiki routes.
    # Required in deployment; /readyz fails while it is unset.
    PLUGIN_PUBLIC_URL: str = ""
    PLUGIN_ACCESS_TOKEN_TTL_SEC: int = 3600
    PLUGIN_REFRESH_TOKEN_TTL_SEC: int = 30 * 24 * 3600
    PLUGIN_AUTH_CODE_TTL_SEC: int = 300
    PLUGIN_AUTH_TRANSACTION_TTL_SEC: int = 600
    # DCR clients are public to register; bound their lifetime, count and registration rate.
    # Expire unused clients after this interval; token issuance extends them for the refresh-token lifetime.
    PLUGIN_UNUSED_CLIENT_TTL_SEC: int = 24 * 3600
    PLUGIN_MAX_OAUTH_CLIENTS: int = 5000
    PLUGIN_REGISTER_IP_RATE_LIMIT: int = 10
    PLUGIN_REGISTER_RATE_WINDOW_SEC: int = 3600
    # Redacted plugin request/response JSONL. An empty path keeps only stdout summaries.
    PLUGIN_REQUEST_LOG_PATH: str = ""
    PLUGIN_REQUEST_LOG_MAX_BODY_BYTES: int = 16 * 1024
    PLUGIN_REQUEST_LOG_MAX_FILE_BYTES: int = 20 * 1024 * 1024
    PLUGIN_REQUEST_LOG_BACKUP_COUNT: int = 5
    # SQLite ledger for image candidates, preapprovals, drafts and task queues; keep it on a volume.
    PLUGIN_DB_PATH: str = "/data/plugin/plugin.sqlite3"
    PLUGIN_WEB_APPROVAL_ENABLED: bool = True
    PLUGIN_APPROVAL_TTL_SEC: int = 15 * 60
    PLUGIN_APPROVAL_TIMEOUT_SEC: int = 60
    PLUGIN_PUBLISH_RETRY_GRACE_SEC: int = 60
    PLUGIN_PUBLISH_LEASE_SEC: int = 300
    # Verified account IDs preauthorized by an administrator for editing/publishing existing product pages only.
    PLUGIN_AUTOMATION_EDIT_ACCOUNTS: str = ""
    PLUGIN_EXTERNAL_IMAGE_TIMEOUT_SEC: int = 20
    # Existing Wiki file checks in prepare_document; reaching a limit does not complete the search.
    PHOTO_PREPARE_MAX_LOOKUPS: int = 3
    PHOTO_PREPARE_TIMEOUT_SEC: float = 5
    PHOTO_MIN_LONG_EDGE: int = Field(default=600, ge=1)
    PHOTO_MIN_SHORT_EDGE: int = Field(default=300, ge=1)
    PHOTO_MAX_ASPECT_RATIO: float = Field(default=5.0, ge=1)
    PHOTO_MAX_CANDIDATES: int = Field(default=20, ge=1, le=100)
    PHOTO_ACQUIRE_MAX_REQUESTS: int = Field(default=40, ge=1, le=200)
    PHOTO_ACQUIRE_TIMEOUT_SEC: float = Field(default=60, gt=0, le=240)
    PHOTO_NOT_FOUND_RECHECK_SEC: int = Field(default=86400, ge=1)
    PHOTO_MAX_ATTEMPTS: int = Field(default=5, ge=1)
    PHOTO_MAX_RETRY_SEC: int = Field(default=86400, ge=1)
    PHOTO_BACKFILL_BATCH: int = 5
    PHOTO_BACKFILL_RETRY_SEC: int = 3600
    SESSION_TTL_SEC: int = 30 * 24 * 3600
    # Template list and TemplateData cache duration; zero disables caching.
    TEMPLATEDATA_CACHE_SEC: int = 300
    # Comma-separated Wiki usernames with administrator access to imports and queues.
    ADMIN_USERNAMES: str = ""

    # Limits for document actions (users/admins separately) and login attempts (IP/account).
    USER_JOB_RATE_LIMIT: int = 20
    ADMIN_JOB_RATE_LIMIT: int = 120
    JOB_RATE_WINDOW_SEC: int = 3600
    # Unsaved draft previews change nothing, so they do not use up the document action limit.
    PREVIEW_RATE_LIMIT: int = 120
    PREVIEW_RATE_WINDOW_SEC: int = 3600
    LOGIN_IP_RATE_LIMIT: int = 10
    LOGIN_ACCOUNT_RATE_LIMIT: int = 8
    LOGIN_RATE_WINDOW_SEC: int = 600

    @property
    def web_public_url(self) -> str:
        """Return the workspace origin, with the wiki origin as the default.

        Empty when no public URL is configured. Origin checks must refuse an empty value.
        """
        parsed = urlsplit(self.WEB_PUBLIC_URL or self.MW_PUBLIC_URL or self.PLUGIN_PUBLIC_URL)
        if not parsed.scheme or not parsed.netloc:
            return ""
        return f"{parsed.scheme}://{parsed.netloc}"

    @property
    def cookie_secure(self) -> bool:
        """Return whether the public HTTPS URL requires Secure cookies."""
        return self.web_public_url.lower().startswith("https://")

    @property
    def plugin_public_url(self) -> str:
        return self.PLUGIN_PUBLIC_URL.strip().rstrip("/")

    @property
    def plugin_resource_url(self) -> str:
        return f"{self.plugin_public_url}/mcp"

    @property
    def admin_usernames(self) -> set[str]:
        """Return Wiki usernames with administrator access."""
        return {name.strip() for name in self.ADMIN_USERNAMES.split(",") if name.strip()}


settings = Settings()
