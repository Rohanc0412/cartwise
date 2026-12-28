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


def test_an_empty_session_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SESSION_SECRET", "")

    with pytest.raises(ValidationError, match="session_secret"):
        Settings()
