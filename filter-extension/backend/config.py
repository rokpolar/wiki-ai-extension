from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MW_PLACEHOLDER_MARKERS = ("your-wiki-site.com",)


class Settings(BaseSettings):
    """환경 변수와 .env에서 filter-extension 설정을 로드한다."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # 위키 (읽기 전용)
    MW_SITE_URL: str = ""  # API 호출용 (예: https://sffwiki.org/)
    MW_PUBLIC_URL: str = ""  # 브라우저 링크/썸네일용 공개 URL

    # 공개 URL 경로 접두사 (예: /filter-extension). 비우면 루트(/).
    FILTER_EXTENSION_BASE_PATH: str = "/filter-extension"

    # 캐시
    REDIS_URL: str = "redis://localhost:6379/0"
    CACHE_TTL_SEC: int = 60
    STALE_CACHE_TTL_SEC: int = 86400
    FILTER_REFRESH_TOKEN: str = ""
    FILTER_REFRESH_MIN_INTERVAL_SEC: int = 60

    # 부품군(틀) 식별 휴리스틱
    # 쉼표 구분. 부품군에서 제외할 틀 (후기=빌드, 부품링크=헬퍼 등)
    PART_TEMPLATE_DENYLIST: str = "후기,부품링크,잡템"
    # 비우면 자동 탐지. 채우면 이 목록만 부품군으로 노출.
    PART_TEMPLATE_ALLOWLIST: str = ""
    # 부품군으로 인정할 최소 ns0 transclusion 수
    MIN_TRANSCLUSIONS: int = 1

    # MediaWiki API 매너
    HTTP_USER_AGENT: str = (
        "sffwiki-filter-extension/0.1 (read-only; contact: admin@sffwiki.org)"
    )
    REQUEST_TIMEOUT: int = 20
    API_MAXLAG: int = 5
    THUMB_WIDTH: int = 400
    MAX_PAGES_PER_GROUP: int = Field(default=10000, ge=1, le=10000)
    CARGO_PRODUCT_INDEX: bool = False

    MOCK_MODE: bool = False

    @property
    def has_valid_mediawiki_config(self) -> bool:
        if not self.MW_SITE_URL:
            return False
        return not any(m in self.MW_SITE_URL for m in MW_PLACEHOLDER_MARKERS)

    @property
    def is_mediawiki_mock(self) -> bool:
        return self.MOCK_MODE

    @property
    def filter_base_path(self) -> str:
        """공개 URL 접두 경로를 정규화한 문자열로 반환한다."""
        path = (self.FILTER_EXTENSION_BASE_PATH or "").strip()
        if not path:
            return ""
        return ("/" + path.lstrip("/")).rstrip("/") or ""

    @property
    def public_url(self) -> str:
        """브라우저용 공개 위키 URL (없으면 MW_SITE_URL)."""
        return (self.MW_PUBLIC_URL or self.MW_SITE_URL or "").strip()

    @property
    def denylist(self) -> set[str]:
        return {n.strip() for n in self.PART_TEMPLATE_DENYLIST.split(",") if n.strip()}

    @property
    def allowlist(self) -> set[str]:
        return {n.strip() for n in self.PART_TEMPLATE_ALLOWLIST.split(",") if n.strip()}


settings = Settings()
