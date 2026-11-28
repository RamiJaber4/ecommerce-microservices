import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from user_service.core.config import get_settings

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


def test_settings_read_database_url_from_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:secret@localhost:5432/users")
    get_settings.cache_clear()

    try:
        assert get_settings().database_url == "postgresql+psycopg://user:secret@localhost:5432/users"
    finally:
        get_settings.cache_clear()


def test_short_jwt_secret_is_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "too-short")
    get_settings.cache_clear()

    with pytest.raises(ValidationError):
        get_settings()


def test_importing_app_does_not_require_database_url(tmp_path: Path):
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    env["PYTHONPATH"] = str(SRC_DIR)

    # Run from an empty directory so no local .env file can supply DATABASE_URL.
    result = subprocess.run(
        [sys.executable, "-c", "import user_service.main"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
