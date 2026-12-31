from pathlib import Path

import pytest
from commerce_api.settings import DEVELOPMENT_SECRET, Settings
from pydantic import ValidationError


def test_environment_overrides_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = ["POSTGRES_USER=file", "POSTGRES_PASSWORD=file", "POSTGRES_DB=file", "UNRELATED=1"]
    (tmp_path / ".env").write_text("\n".join(lines))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTGRES_USER", "environment")
    for name in ("POSTGRES_PASSWORD", "POSTGRES_DB"):
        monkeypatch.delenv(name, raising=False)

    settings = Settings()

    assert settings.postgres_user == "environment"
    assert settings.postgres_db == "file"
    assert settings.postgres_password.get_secret_value() == "file"
    assert "password=SecretStr('**********')" in repr(settings)


def test_defaults_match_the_local_postgres(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # No .env here.
    for name in ("HOST", "PORT", "USER", "PASSWORD", "DB"):
        monkeypatch.delenv(f"POSTGRES_{name}", raising=False)

    url = Settings().database_url.render_as_string(hide_password=False)

    assert url == "postgresql+asyncpg://cartwise:cartwise@127.0.0.1:5442/cartwise"


@pytest.mark.parametrize("secret", [None, DEVELOPMENT_SECRET, "x" * 31])
def test_production_needs_its_own_session_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, secret: str | None
) -> None:
    monkeypatch.chdir(tmp_path)  # No .env here.
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("SESSION_SECRET", secret)

    with pytest.raises(ValidationError, match="SESSION_SECRET"):
        Settings()

    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    assert Settings().session_secret.get_secret_value() == "x" * 32


def test_the_limit_per_product_is_5_unless_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # No .env here.
    monkeypatch.delenv("MAX_UNITS_PER_PRODUCT", raising=False)
    assert Settings().max_units_per_product == 5

    monkeypatch.setenv("MAX_UNITS_PER_PRODUCT", "3")
    assert Settings().max_units_per_product == 3

    monkeypatch.setenv("MAX_UNITS_PER_PRODUCT", "0")
    with pytest.raises(ValidationError, match="max_units_per_product"):
        Settings()


def test_a_limit_above_the_check_of_the_database_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAX_UNITS_PER_PRODUCT", "6")

    with pytest.raises(ValidationError, match="max_units_per_product"):
        Settings()


def test_an_empty_session_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SESSION_SECRET", "")

    with pytest.raises(ValidationError, match="session_secret"):
        Settings()


def test_production_refuses_the_naive_inventory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # No .env here.
    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    monkeypatch.setenv("INVENTORY_MODE", "naive")
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValidationError, match="INVENTORY_MODE"):
        Settings()

    monkeypatch.setenv("APP_ENV", "development")
    assert Settings().inventory_mode == "naive"

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INVENTORY_MODE", "atomic")
    assert Settings().inventory_mode == "atomic"
