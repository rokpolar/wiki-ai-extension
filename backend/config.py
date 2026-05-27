import os
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MW_PLACEHOLDER_MARKERS = (
    "your-wiki-site.com",
    "your_bot_username",
    "your_bot_password",
)

API_KEY_PLACEHOLDER_MARKERS = (
    "your_openrouter_api_key",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"

    OPENROUTER_API_KEY: str = ""
    # AI_MODEL: str = "google/gemma-4-31b-it:free"
    AI_MODEL: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"

    MW_SITE_URL: str = ""
    MW_BOT_USERNAME: str = ""
    MW_BOT_PASSWORD: str = ""

    MOCK_MODE: bool = False
    PAGE_CONFLICT_POLICY: str = "reject"

    CELERY_TASK_SOFT_TIME_LIMIT: int = 300
    CELERY_TASK_TIME_LIMIT: int = 360
    CELERY_RESULT_EXPIRES: int = 86400
    OPENROUTER_RETRY_DELAY_SEC: int = 10

    MAX_IMAGES: int = 4
    MAX_IMAGE_SIZE_BYTES: int = 10 * 1024 * 1024

    DC_MAX_IMAGES: int = 10
    DC_MAX_IMAGE_BYTES: int = 10 * 1024 * 1024
    DC_FETCH_TIMEOUT: int = 15
    DC_REQUEST_DELAY_SEC: float = 1.0

    MW_PUBLIC_URL: str = ""

    @field_validator("PAGE_CONFLICT_POLICY")
    @classmethod
    def validate_conflict_policy_value(cls, value: str) -> str:
        allowed = {"reject", "suffix", "append", "overwrite"}
        if value not in allowed:
            raise ValueError(f"PAGE_CONFLICT_POLICY는 {sorted(allowed)} 중 하나여야 합니다.")
        return value

    @property
    def has_valid_openrouter_key(self) -> bool:
        if not self.OPENROUTER_API_KEY:
            return False
        return not any(m in self.OPENROUTER_API_KEY for m in API_KEY_PLACEHOLDER_MARKERS)

    @property
    def has_valid_mediawiki_config(self) -> bool:
        if not all([self.MW_SITE_URL, self.MW_BOT_USERNAME, self.MW_BOT_PASSWORD]):
            return False
        combined = f"{self.MW_SITE_URL}{self.MW_BOT_USERNAME}{self.MW_BOT_PASSWORD}"
        return not any(m in combined for m in MW_PLACEHOLDER_MARKERS)

    @property
    def is_mediawiki_mock(self) -> bool:
        if self.MOCK_MODE:
            return True
        return not self.has_valid_mediawiki_config

    def validate_openrouter_key(self) -> None:
        if not self.has_valid_openrouter_key:
            raise ValueError(
                "OPENROUTER_API_KEY가 설정되지 않았거나 placeholder 값입니다. "
                ".env 파일을 확인하세요."
            )


settings = Settings()
