from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MW_PLACEHOLDER_MARKERS = ("your-wiki-site.com",)

API_KEY_PLACEHOLDER_MARKERS = (
    "your_openrouter_api_key",
)


class Settings(BaseSettings):
    """환경 변수와 .env에서 애플리케이션 설정을 로드한다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"

    OPENROUTER_API_KEY: str = ""
    AI_MODEL: str = "google/gemma-4-31b-it:free"
    # Gemma 429 시 전환할 2순위 모델
    AI_MODEL_FALLBACK: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"

    MW_SITE_URL: str = ""

    MOCK_MODE: bool = False
    PAGE_CONFLICT_POLICY: str = "reject"

    CELERY_TASK_SOFT_TIME_LIMIT: int = 300
    CELERY_TASK_TIME_LIMIT: int = 360
    CELERY_RESULT_EXPIRES: int = 86400
    OPENROUTER_RETRY_DELAY_SEC: int = 30

    MAX_IMAGES: int = 4
    MAX_IMAGE_SIZE_BYTES: int = 10 * 1024 * 1024

    DC_MAX_IMAGES: int = 10
    DC_MAX_IMAGE_BYTES: int = 10 * 1024 * 1024
    DC_FETCH_TIMEOUT: int = 15
    DC_REQUEST_DELAY_SEC: float = 1.0

    # DC 갤러리 기반 신규 사용자 자동 승인
    AUTO_APPROVAL_ENABLED: bool = False
    AUTO_APPROVAL_DRY_RUN: bool = True
    AUTO_APPROVAL_INTERVAL_SEC: int = 30
    AUTO_APPROVAL_GALLERY_ID: str = "upza"
    AUTO_APPROVAL_REQUIRED_GALLERY: str = "SFF"
    AUTO_APPROVAL_MIN_POSTS: int = 100
    AUTO_APPROVAL_DB_PATH: str = "/data/approvals/approvals.sqlite3"
    AUTO_APPROVAL_DC_REQUEST_DELAY_SEC: float = 1.5
    AUTO_APPROVAL_VERIFY_RATE_LIMIT: str = "10/m"
    AUTO_APPROVAL_ACTIVITY_CACHE_SEC: int = 24 * 3600
    AUTO_APPROVAL_MAX_RETRIES: int = 5
    AUTO_APPROVAL_RETRY_DELAY_SEC: int = 120
    AUTO_APPROVAL_PARSE_FAILURE_ALERT_THRESHOLD: int = 3
    AUTO_APPROVAL_ALERT_COOLDOWN_SEC: int = 3600
    AUTO_APPROVAL_ALERT_WEBHOOK_URL: str = ""
    MW_APPROVAL_USERNAME: str = ""
    MW_APPROVAL_PASSWORD: str = ""

    MAX_TEXT_LENGTH: int = 8000
    MAX_APPEND_TEXT_LENGTH: int = 4000

    MW_PUBLIC_URL: str = ""

    # 공개 URL 경로 접두사 (예: /ai-extension). 비우면 루트(/)에 마운트.
    AI_EXTENSION_BASE_PATH: str = ""

    QUEUE_JOB_TTL_SEC: int = 7 * 24 * 3600
    # 운영자 대시보드 통계·로그·작업 메타 보관 일수
    ADMIN_STATS_RETENTION_DAYS: int = 90
    # 쉼표로 구분된 위키 사용자명 — 실패 대기열 조회·재시도 권한
    QUEUE_ADMIN_USERNAMES: str = ""

    DRAFT_STORAGE_ROOT: str = "/tmp/ai_extension_drafts"
    DRAFT_TTL_SEC: int = 30 * 24 * 3600
    DRAFT_MAX_PER_USER: int = 30

    # 부품 수집 봇 (ingest 전용 OpenRouter)
    BOT_INGEST_ENABLED: bool = True
    BOT_AI_MODEL: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
    BOT_AI_MODEL_FALLBACK: str = "google/gemma-4-31b-it:free"
    BOT_INGEST_DAILY_CALL_LIMIT: int = 600
    BOT_MANIFEST_PATH: str = ""
    BOT_SEED_INTERVAL_SEC: int = 120
    BOT_SEED_DEFER_SEC: int = 3600
    BOT_MAX_ATTEMPTS: int = 5
    BOT_DRAFT_TTL_SEC: int = 60 * 24 * 3600
    BOT_INGEST_SOFT_TIME_LIMIT: int = 300
    BOT_INGEST_TIME_LIMIT: int = 360
    BOT_BEAT_INTERVAL_SEC: int = 120
    BOT_SOURCE_PARSE_TTL_SEC: int = 6 * 3600
    BOT_CIRCUIT_WINDOW_SEC: int = 600
    BOT_CIRCUIT_FETCH_THRESHOLD: int = 5
    BOT_CIRCUIT_LLM_THRESHOLD: int = 5
    BOT_CIRCUIT_OPEN_SEC: int = 1800
    BOT_MAX_ENRICH_URLS: int = 2
    BOT_DANAWA_DETAIL_DELAY_SEC: float = 2.0
    BOT_DANAWA_DETAIL_MAX_CHARS: int = 6000
    BOT_BULK_MAX_INFLIGHT: int = 5
    BOT_DDG_TIMEOUT_SEC: float = 20.0

    @field_validator("PAGE_CONFLICT_POLICY")
    @classmethod
    def validate_conflict_policy_value(cls, value: str) -> str:
        """페이지 충돌 처리 정책 값이 허용 목록인지 검증한다."""
        allowed = {"reject", "suffix", "append", "overwrite"}
        if value not in allowed:
            raise ValueError(f"PAGE_CONFLICT_POLICY는 {sorted(allowed)} 중 하나여야 합니다.")
        return value

    @property
    def has_valid_openrouter_key(self) -> bool:
        """OpenRouter API 키가 설정되어 있고 placeholder가 아닌지 판단한다."""
        if not self.OPENROUTER_API_KEY:
            return False
        return not any(m in self.OPENROUTER_API_KEY for m in API_KEY_PLACEHOLDER_MARKERS)

    @property
    def has_valid_mediawiki_config(self) -> bool:
        """위키 URL이 설정되어 있고 placeholder가 아닌지 판단한다."""
        if not self.MW_SITE_URL:
            return False
        return not any(m in self.MW_SITE_URL for m in MW_PLACEHOLDER_MARKERS)

    @property
    def is_mediawiki_mock(self) -> bool:
        """Mock 모드이거나 위키 설정이 없어 모의 동작하는지 판단한다."""
        if self.MOCK_MODE:
            return True
        return not self.has_valid_mediawiki_config

    def validate_openrouter_key(self) -> None:
        """OpenRouter API 키가 없거나 placeholder이면 ValueError를 발생시킨다."""
        if not self.has_valid_openrouter_key:
            raise ValueError(
                "OPENROUTER_API_KEY가 설정되지 않았거나 placeholder 값입니다. "
                ".env 파일을 확인하세요."
            )

    @property
    def ai_extension_base_path(self) -> str:
        """공개 URL 접두 경로를 정규화한 문자열로 반환한다."""
        path = (self.AI_EXTENSION_BASE_PATH or "").strip()
        if not path:
            return ""
        return ("/" + path.lstrip("/")).rstrip("/") or ""

    @property
    def cookie_path(self) -> str:
        """세션 쿠키에 사용할 path 속성 값을 반환한다."""
        return self.ai_extension_base_path or "/"

    @property
    def cookie_secure(self) -> bool:
        """공개 URL이 HTTPS이면 Secure 쿠키 플래그 사용 여부를 반환한다."""
        return self.MW_PUBLIC_URL.strip().lower().startswith("https://")

    @property
    def queue_admin_usernames(self) -> set[str]:
        """실패 대기열 관리 권한이 있는 위키 사용자명 집합을 반환한다."""
        return {name.strip() for name in self.QUEUE_ADMIN_USERNAMES.split(",") if name.strip()}


settings = Settings()
