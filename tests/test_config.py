import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def load() -> Settings:
    return Settings(_env_file=None)


def test_defaults_are_valid_for_development() -> None:
    assert load().environment is Environment.DEVELOPMENT


def test_allowed_origins_are_split_on_commas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.test, https://b.test:8443")
    assert load().allowed_origins == ["https://a.test", "https://b.test:8443"]


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_database_url_always_uses_psycopg(monkeypatch: pytest.MonkeyPatch, scheme: str) -> None:
    monkeypatch.setenv("DATABASE_URL", f"{scheme}://user:p%40ss@db:5432/app")
    url = load().database_url.get_secret_value()
    assert url == "postgresql+psycopg://user:p%40ss@db:5432/app"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ALLOWED_ORIGINS", "https://a.test/"),
        ("ALLOWED_ORIGINS", "*"),
        ("DATABASE_URL", "mysql://user:hunter2@db/app"),
        ("DATABASE_URL", "hunter2"),
        ("LOG_LEVEL", "loud"),
        ("RATE_LIMIT_MAX", "0"),
    ],
)
def test_invalid_values_are_rejected_without_being_quoted(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as error:
        load()
    assert name.lower() in str(error.value)
    assert "hunter2" not in str(error.value)


def test_production_requires_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        load()
