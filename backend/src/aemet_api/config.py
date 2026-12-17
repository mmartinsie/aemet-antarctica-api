"""Application settings, read from environment variables (or a local .env file)."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # SecretStr keeps the key out of logs and error messages by accident.
    aemet_api_key: SecretStr = Field(description="Personal API key from AEMET OpenData")
    aemet_base_url: str = "https://opendata.aemet.es/opendata"

    # Network behaviour towards AEMET.
    aemet_timeout_seconds: float = 30.0
    aemet_max_retries: int = 3
    aemet_backoff_seconds: float = 1.0

    # Longest range one request may ask for. AEMET allows one month per call, so a year
    # means 12 calls: a limit protects AEMET (and us) from very large requests.
    max_range_days: int = 366

    # SQLite cache (Part 2). AEMET updates its data a few times per day.
    database_path: str = "aemet_cache.sqlite3"
    # Recent days (AEMET may still add or correct rows) are downloaded again after this.
    cache_ttl_minutes: int = 180
    # A day downloaded when it was already this old is final: never downloaded again.
    # Assumption to check with real data: how late does AEMET complete a day?
    cache_settle_days: int = 3

    # Web pages allowed to call the API from a browser (Part 3). The default is the Vite
    # development server. As an environment variable, a JSON list:
    # CORS_ORIGINS='["https://traders.example.com"]'
    cors_origins: list[str] = ["http://localhost:5173"]

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    """One Settings object for the whole app. Tests can override it."""
    return Settings()
