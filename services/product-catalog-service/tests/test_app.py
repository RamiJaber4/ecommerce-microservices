import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine

from product_catalog_service.core.config import Settings

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


def test_health(client: TestClient):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_jwks_url_is_required(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("JWKS_URL")

    with pytest.raises(ValidationError, match="jwks_url"):
        Settings(_env_file=None)


def test_importing_app_does_not_require_settings(tmp_path: Path):
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"DATABASE_URL", "JWKS_URL", "INTERNAL_API_KEY"}
    }
    env["PYTHONPATH"] = str(SRC_DIR)

    # Run from an empty directory so no local .env file can supply the settings.
    result = subprocess.run(
        [sys.executable, "-c", "import product_catalog_service.main"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_models_match_migrations(engine: Engine, alembic_config: Config):
    # Fails when a model changed without a migration (the same check as `alembic check`).
    command.check(alembic_config)


def test_migrations_downgrade_and_upgrade_cleanly(engine: Engine, alembic_config: Config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
