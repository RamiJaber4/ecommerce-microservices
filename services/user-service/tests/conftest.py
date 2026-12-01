import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from user_service.core.config import get_settings
from user_service.core.keys import get_signing_key
from user_service.database.models import Base
from user_service.database.session import get_db
from user_service.main import app

SERVICE_DIR = Path(__file__).resolve().parents[1]

# Defaults to a separate database on the user-db container from infrastructure/docker-compose.yml.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://user_service:user_service@localhost:5433/user_service_test",
)


def generate_private_key_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


# Generated per test run, so no key material is committed to the repository.
TEST_PRIVATE_KEY_PEM = generate_private_key_pem()


def _ensure_database_exists(url: str) -> None:
    target = make_url(url)
    # Every test truncates its tables, so refuse anything that could be a real database.
    if not target.database or not target.database.endswith("_test"):
        pytest.exit(f"TEST_DATABASE_URL must name a database ending in '_test', got {url!r}")

    # CREATE DATABASE cannot run inside a transaction, so connect to the server's default
    # "postgres" database in autocommit mode.
    admin_engine = create_engine(
        target.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        # Fail fast with the hint below instead of waiting minutes when PostgreSQL is down.
        connect_args={"connect_timeout": 3},
    )
    try:
        with admin_engine.connect() as connection:
            exists = connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": target.database},
            )
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{target.database}"'))
    except OperationalError as error:
        pytest.exit(
            f"Cannot reach the test PostgreSQL at {target.render_as_string()}.\n"
            "Start it with: docker compose -f infrastructure/docker-compose.yml up -d user-db\n"
            f"({error.orig})",
        )
    finally:
        admin_engine.dispose()


def _alembic_config() -> Config:
    return Config(SERVICE_DIR / "alembic.ini")


@pytest.fixture(autouse=True)
def settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Settings and the parsed key are cached, so clear the caches around each test to pick up
    # these values.
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("JWT_PRIVATE_KEY", TEST_PRIVATE_KEY_PEM)
    monkeypatch.delenv("JWT_PRIVATE_KEY_FILE", raising=False)
    _clear_caches()
    yield
    _clear_caches()


def _clear_caches() -> None:
    get_settings.cache_clear()
    get_signing_key.cache_clear()


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    _ensure_database_exists(TEST_DATABASE_URL)

    # Build the schema with the real migrations rather than create_all, so the tests also prove
    # the migrations work on PostgreSQL. alembic/env.py reads DATABASE_URL from the settings.
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
        monkeypatch.setenv("JWT_PRIVATE_KEY", TEST_PRIVATE_KEY_PEM)
        get_settings.cache_clear()
        command.downgrade(_alembic_config(), "base")
        command.upgrade(_alembic_config(), "head")
        get_settings.cache_clear()

    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    yield migrated_engine
    # Empty every table after each test so tests cannot see each other's rows.
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with migrated_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def alembic_config() -> Config:
    return _alembic_config()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def override_get_db() -> Iterator[Session]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
