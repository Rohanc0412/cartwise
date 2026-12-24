from pathlib import Path

import pytest
from search_api.settings import Settings


def test_defaults_match_the_local_services(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # No .env here.
    for name in ("HOST", "PORT", "USER", "PASSWORD", "DB"):
        monkeypatch.delenv(f"POSTGRES_{name}", raising=False)
        monkeypatch.delenv(f"REDIS_{name}", raising=False)

    settings = Settings()

    url = settings.database_url.render_as_string(hide_password=False)
    assert url == "postgresql+asyncpg://cartwise:cartwise@127.0.0.1:5442/cartwise"
    assert "password=SecretStr('**********')" in repr(settings)
    assert (settings.redis_host, settings.redis_port) == ("127.0.0.1", 6389)
