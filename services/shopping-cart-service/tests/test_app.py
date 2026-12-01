import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientConnectionError
from pydantic import ValidationError
from sqlalchemy import Engine

from shopping_cart_service.core.config import Settings

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
REQUIRED_SETTINGS = {"DATABASE_URL", "JWKS_URL", "CATALOG_URL"}


def test_health(client: TestClient):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("variable", sorted(REQUIRED_SETTINGS))
def test_required_settings(monkeypatch: pytest.MonkeyPatch, variable: str):
    monkeypatch.delenv(variable)

    with pytest.raises(ValidationError, match=variable.lower()):
        Settings(_env_file=None)


def test_importing_app_does_not_require_settings(tmp_path: Path):
    env = {key: value for key, value in os.environ.items() if key not in REQUIRED_SETTINGS}
    env["PYTHONPATH"] = str(SRC_DIR)

    # Run from an empty directory so no local .env file can supply the settings.
    result = subprocess.run(
        [sys.executable, "-c", "import shopping_cart_service.main"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_unreachable_key_set_returns_503(client: TestClient, user_headers: dict, fake_jwks):
    fake_jwks.error = PyJWKClientConnectionError("connection refused")

    assert client.get("/cart", headers=user_headers).status_code == 503


def test_models_match_migrations(engine: Engine, alembic_config: Config):
    command.check(alembic_config)


def test_migrations_downgrade_and_upgrade_cleanly(engine: Engine, alembic_config: Config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
