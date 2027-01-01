from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

DRIVER = "postgresql+psycopg"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TEST = "test"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class Settings(BaseSettings):
    """Typed settings. Each field is read from the environment variable of the same name."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )

    app_name: str = "fastapi-starter"
    environment: Environment = Environment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    database_url: SecretStr = SecretStr(f"{DRIVER}://app:app@localhost:5433/app")
    # NoDecode: the value is a comma-separated list, not JSON.
    allowed_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
    ]
    rate_limit_max: int = Field(default=100, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)
    request_timeout_seconds: float = Field(default=30, gt=0)
    max_body_bytes: int = Field(default=1024 * 1024, gt=0)

    @field_validator("log_level", mode="before")
    @classmethod
    def accept_any_case(cls, value: str) -> str:
        return value.upper()

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("allowed_origins")
    @classmethod
    def require_bare_origins(cls, value: list[str]) -> list[str]:
        for origin in value:
            parts = urlsplit(origin)
            if (
                parts.scheme not in ("http", "https")
                or origin != f"{parts.scheme}://{parts.netloc}"
            ):
                raise ValueError("use bare origins like https://example.com (no trailing slash)")
        return value

    @field_validator("database_url")
    @classmethod
    def use_psycopg(cls, value: SecretStr) -> SecretStr:
        """Hosts hand out postgres:// or postgresql:// URLs, which name no driver."""
        try:
            url = make_url(value.get_secret_value())
        except ArgumentError, ValueError:
            # The original error can quote the URL, which holds the password.
            raise ValueError("not a valid database URL") from None
        if url.drivername not in ("postgres", "postgresql", DRIVER):
            raise ValueError("must be a PostgreSQL URL")
        return SecretStr(url.set(drivername=DRIVER).render_as_string(hide_password=False))

    @model_validator(mode="after")
    def require_production_database(self) -> Self:
        if self.is_production and "database_url" not in self.model_fields_set:
            raise ValueError("DATABASE_URL is required in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment is Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    return Settings()
