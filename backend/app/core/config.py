from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """환경 변수와 .env에서 애플리케이션 설정을 로드한다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 앱 데이터·세션·Celery broker/result가 모두 이 Redis를 쓴다
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_CONNECT_TIMEOUT_SEC: float = Field(default=3.0, gt=0, le=30)
    REDIS_SOCKET_TIMEOUT_SEC: float = Field(default=5.0, gt=0, le=60)

    # 서버가 위키 API에 접근하는 URL (도커 내부 주소일 수 있음)
    MW_SITE_URL: str = ""
    # 브라우저용 위키 공개 URL (링크 생성·clientlogin return URL)
    MW_PUBLIC_URL: str = ""

    CELERY_TASK_SOFT_TIME_LIMIT: int = 300
    CELERY_TASK_TIME_LIMIT: int = 360
    CELERY_RESULT_EXPIRES: int = 86400

    MAX_IMAGES: int = 4
    MAX_IMAGE_SIZE_BYTES: int = 10 * 1024 * 1024

    # 외부 페이지 fetch (디시인사이드)
    HTTP_FETCH_TIMEOUT: int = 15
    HTTP_MAX_RESPONSE_BYTES: int = 5 * 1024 * 1024
    SOURCE_MAX_BYTES: int = Field(default=20 * 1024 * 1024, gt=0)
    SOURCE_PDF_PAGE_LIMIT: int = Field(default=10, ge=1, le=20)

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
    # 운영자가 사전 허용한 검증된 account_id. 기존 제품 문서의 수정·게시만 자동 승인한다.
    PLUGIN_AUTOMATION_EDIT_ACCOUNTS: str = ""
    # 사전 승인은 사용자가 확인 창에서 만든 것만 쓴다. 기본 만료와 최대 파일 수.
    PLUGIN_PREAPPROVAL_MAX_TTL_SEC: int = 7 * 24 * 3600
    PLUGIN_PREAPPROVAL_MAX_FILES: int = 30
    PLUGIN_EXTERNAL_IMAGE_TIMEOUT_SEC: int = 20
    # prepare_document의 기존 위키 파일 확인. 제한은 탐색 완료가 아니다.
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

    # 호출 횟수 제한 — 문서 작업(사용자·운영자 따로)과 로그인 시도(IP·계정별)
    USER_JOB_RATE_LIMIT: int = 20
    ADMIN_JOB_RATE_LIMIT: int = 120
    JOB_RATE_WINDOW_SEC: int = 3600
    LOGIN_IP_RATE_LIMIT: int = 10
    LOGIN_ACCOUNT_RATE_LIMIT: int = 8
    LOGIN_RATE_WINDOW_SEC: int = 600

    @property
    def web_public_url(self) -> str:
        """Return the workspace origin, with the wiki origin as the default."""
        parsed = urlsplit(self.WEB_PUBLIC_URL or self.MW_PUBLIC_URL or self.PLUGIN_PUBLIC_URL)
        return f"{parsed.scheme}://{parsed.netloc}"

    @property
    def cookie_secure(self) -> bool:
        """공개 URL이 HTTPS이면 Secure 쿠키 플래그 사용 여부를 반환한다."""
        return self.web_public_url.lower().startswith("https://")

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
