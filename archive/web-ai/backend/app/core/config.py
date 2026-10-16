from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_KEY_PLACEHOLDER_MARKERS = ("your_openrouter_api_key",)
PAGE_CONFLICT_POLICIES = frozenset({"reject", "suffix", "append", "overwrite"})


class Settings(BaseSettings):
    """환경 변수와 .env에서 애플리케이션 설정을 로드한다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 앱 데이터·세션·Celery broker/result가 모두 이 Redis를 쓴다
    REDIS_URL: str = "redis://localhost:6379/0"

    OPENROUTER_API_KEY: str = ""
    AI_MODEL: str = "google/gemma-4-31b-it:free"
    # 429 시 전환할 2순위 모델
    AI_MODEL_FALLBACK: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"

    # 서버가 위키 API에 접근하는 URL (도커 내부 주소일 수 있음)
    MW_SITE_URL: str = ""
    # 브라우저용 위키 공개 URL (링크 생성·clientlogin return URL)
    MW_PUBLIC_URL: str = ""
    PAGE_CONFLICT_POLICY: str = "reject"

    CELERY_TASK_SOFT_TIME_LIMIT: int = 300
    CELERY_TASK_TIME_LIMIT: int = 360
    CELERY_RESULT_EXPIRES: int = 86400
    OPENROUTER_RETRY_DELAY_SEC: int = 30
    OPENROUTER_MAX_RETRIES: int = 3

    MAX_IMAGES: int = 4
    MAX_IMAGE_SIZE_BYTES: int = 10 * 1024 * 1024
    MAX_TEXT_LENGTH: int = 8000
    MAX_APPEND_TEXT_LENGTH: int = 4000

    # 외부 페이지 fetch (디시인사이드)
    HTTP_FETCH_TIMEOUT: int = 15
    HTTP_MAX_RESPONSE_BYTES: int = 5 * 1024 * 1024

    DC_MAX_IMAGES: int = 10
    DC_MAX_IMAGE_BYTES: int = 10 * 1024 * 1024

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
    # Special:BotPasswords에서 발급한 "계정명@봇이름"과 비밀번호
    MW_APPROVAL_USERNAME: str = ""
    MW_APPROVAL_PASSWORD: str = ""

    # 공개 URL 경로 접두사 (예: /ai-extension). 비우면 루트(/)에 마운트.
    AI_EXTENSION_BASE_PATH: str = ""

    # ChatGPT MCP plugin — dedicated public origin is recommended so OAuth discovery
    # can live at the origin root without conflicting with the main wiki routes.
    PLUGIN_PUBLIC_URL: str = "https://sffwiki.org"
    PLUGIN_ACCESS_TOKEN_TTL_SEC: int = 3600
    PLUGIN_REFRESH_TOKEN_TTL_SEC: int = 30 * 24 * 3600
    PLUGIN_AUTH_CODE_TTL_SEC: int = 300
    PLUGIN_AUTH_TRANSACTION_TTL_SEC: int = 600
    # 동적 등록(DCR)된 OAuth 클라이언트 — 인증 없이 누구나 등록할 수 있으므로 수명·개수·빈도를 제한한다.
    # 토큰을 한 번도 받지 않은 클라이언트는 이 시간 뒤 지워지고, 토큰을 받으면 refresh token 수명만큼 연장된다.
    PLUGIN_UNUSED_CLIENT_TTL_SEC: int = 24 * 3600
    PLUGIN_MAX_OAUTH_CLIENTS: int = 5000
    PLUGIN_REGISTER_IP_RATE_LIMIT: int = 10
    PLUGIN_REGISTER_RATE_WINDOW_SEC: int = 3600
    # 플러그인 요청·응답 진단 로그 (JSONL, 비밀값 마스킹). 비우면 파일 없이 표준 출력 요약만 남긴다.
    PLUGIN_REQUEST_LOG_PATH: str = ""
    PLUGIN_REQUEST_LOG_MAX_BODY_BYTES: int = 16 * 1024
    PLUGIN_REQUEST_LOG_MAX_FILE_BYTES: int = 20 * 1024 * 1024
    PLUGIN_REQUEST_LOG_BACKUP_COUNT: int = 5
    # 이미지 후보·사전 승인·초안·작업 큐 원장 (SQLite). 컨테이너 볼륨에 둔다.
    PLUGIN_DB_PATH: str = "/data/plugin/plugin.sqlite3"
    PLUGIN_WEB_APPROVAL_ENABLED: bool = True
    PLUGIN_APPROVAL_TTL_SEC: int = 15 * 60
    PLUGIN_APPROVAL_TIMEOUT_SEC: int = 60
    PLUGIN_PUBLISH_RETRY_GRACE_SEC: int = 60
    PLUGIN_PUBLISH_LEASE_SEC: int = 300
    # 사전 승인은 사용자가 확인 창에서 만든 것만 쓴다. 기본 만료와 최대 파일 수.
    PLUGIN_PREAPPROVAL_MAX_TTL_SEC: int = 7 * 24 * 3600
    PLUGIN_PREAPPROVAL_MAX_FILES: int = 30
    PLUGIN_EXTERNAL_IMAGE_TIMEOUT_SEC: int = 20
    # SFF 제품 후보 수집 (기본 꺼짐). 기간·요청량은 운영에서 조정한다.
    SFF_COLLECTION_GALLERY_ID: str = "sff"
    SFF_COLLECTION_DAYS: int = 90
    SFF_COLLECTION_MAX_PAGES_PER_RUN: int = 5
    SFF_COLLECTION_MAX_POSTS_PER_RUN: int = 100
    SFF_COLLECTION_REQUEST_DELAY_SEC: float = 2.0
    SFF_COLLECTION_REVISIT_DAYS: int = 7
    # Work 실행 한 번에 잡는 작업 수와 lease 시간. 기본은 읽기·초안 모드.
    WORK_MAX_ITEMS_PER_RUN: int = 3
    WORK_LEASE_SEC: int = 1800
    WORK_MAX_ATTEMPTS: int = 3
    WORK_MODE: str = "draft"

    SESSION_TTL_SEC: int = 30 * 24 * 3600
    # 위키 사용자 그룹(pending·sysop 등) 조회 결과 캐시 시간
    USER_GROUPS_CACHE_SEC: int = 60
    # 틀 목록·TemplateData 캐시 시간 (0이면 캐시하지 않음)
    TEMPLATEDATA_CACHE_SEC: int = 300
    # 쉼표로 구분된 위키 사용자명 — 운영자 권한 (디시 가져오기·대기열·대시보드)
    ADMIN_USERNAMES: str = ""

    # 운영자 대시보드 통계·로그·작업 기록 보관 일수
    ADMIN_STATS_RETENTION_DAYS: int = 90

    DRAFT_STORAGE_ROOT: str = "/tmp/ai_extension_drafts"
    DRAFT_TTL_SEC: int = 30 * 24 * 3600
    DRAFT_MAX_PER_USER: int = 30

    # 호출 횟수 제한 — 문서 작업(사용자·운영자 따로)과 로그인 시도(IP·계정별)
    USER_JOB_RATE_LIMIT: int = 20
    ADMIN_JOB_RATE_LIMIT: int = 120
    JOB_RATE_WINDOW_SEC: int = 3600
    LOGIN_IP_RATE_LIMIT: int = 10
    LOGIN_ACCOUNT_RATE_LIMIT: int = 8
    LOGIN_RATE_WINDOW_SEC: int = 600

    @field_validator("PAGE_CONFLICT_POLICY")
    @classmethod
    def validate_conflict_policy_value(cls, value: str) -> str:
        """페이지 충돌 처리 정책 값이 허용 목록인지 검증한다."""
        if value not in PAGE_CONFLICT_POLICIES:
            raise ValueError(
                f"PAGE_CONFLICT_POLICY는 {sorted(PAGE_CONFLICT_POLICIES)} 중 하나여야 합니다."
            )
        return value

    @property
    def has_valid_openrouter_key(self) -> bool:
        """OpenRouter API 키가 설정되어 있고 placeholder가 아닌지 판단한다."""
        if not self.OPENROUTER_API_KEY:
            return False
        return not any(m in self.OPENROUTER_API_KEY for m in API_KEY_PLACEHOLDER_MARKERS)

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
    def plugin_public_url(self) -> str:
        return self.PLUGIN_PUBLIC_URL.strip().rstrip("/")

    @property
    def plugin_resource_url(self) -> str:
        return f"{self.plugin_public_url}/mcp"

    @property
    def admin_usernames(self) -> set[str]:
        """운영자 권한이 있는 위키 사용자명 집합을 반환한다."""
        return {name.strip() for name in self.ADMIN_USERNAMES.split(",") if name.strip()}


settings = Settings()
