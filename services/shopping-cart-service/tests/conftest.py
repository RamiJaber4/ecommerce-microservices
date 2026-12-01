import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import jwt
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from uuid6 import uuid7

from shopping_cart_service.auth.tokens import get_jwk_client
from shopping_cart_service.catalog.client import CatalogClient, get_catalog_client
from shopping_cart_service.core.config import get_settings
from shopping_cart_service.database.models import Base
from shopping_cart_service.database.session import get_db
from shopping_cart_service.main import app

SERVICE_DIR = Path(__file__).resolve().parents[1]

# Defaults to a separate database on the product-db container from
# infrastructure/docker-compose.yml.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://shopping_cart:shopping_cart@localhost:5435/shopping_cart_test",
)
# Never fetched: tests serve the key set from memory (see fake_jwks below).
TEST_JWKS_URL = "http://user-service.invalid/.well-known/jwks.json"
TEST_KID = "test-key"
# Never contacted: tests answer catalog requests in memory (see FakeCatalog below).
TEST_CATALOG_URL = "http://product-catalog.invalid"


def generate_private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


# Stands in for the User Service's signing key; generated per run, so nothing is committed.
SIGNING_KEY = generate_private_key()


def public_jwks(private_key: rsa.RSAPrivateKey = SIGNING_KEY, kid: str = TEST_KID) -> dict:
    jwk = RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": kid, "use": "sig", "alg": "RS256"}]}


def make_token(
    role: str = "customer",
    *,
    key: rsa.RSAPrivateKey | None = SIGNING_KEY,
    kid: str | None = TEST_KID,
    algorithm: str = "RS256",
    **overrides,
) -> str:
    """A token as the User Service would issue it; pass a claim as None to leave it out."""
    now = datetime.now(UTC)
    claims = {
        "iss": "user-service",
        "aud": "ecommerce",
        "sub": str(uuid7()),
        "role": role,
        "ver": 0,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(overrides)
    claims = {name: value for name, value in claims.items() if value is not None}
    headers = {"kid": kid} if kid is not None else None
    return jwt.encode(claims, key, algorithm=algorithm, headers=headers)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class FakeJwks:
    """Replaces the HTTP fetch of the User Service's JWKS and counts the fetches."""

    def __init__(self) -> None:
        self.key_set = public_jwks()
        self.fetches = 0
        self.error: Exception | None = None

    def fetch_data(self, client: PyJWKClient) -> dict:
        self.fetches += 1
        if self.error is not None:
            raise self.error
        return self.key_set


@pytest.fixture(autouse=True)
def settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Settings and the JWKS client are cached, so clear the caches around each test.
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("JWKS_URL", TEST_JWKS_URL)
    monkeypatch.setenv("CATALOG_URL", TEST_CATALOG_URL)
    _clear_caches()
    yield
    _clear_caches()


def _clear_caches() -> None:
    get_settings.cache_clear()
    get_jwk_client.cache_clear()


@pytest.fixture(autouse=True)
def fake_jwks(monkeypatch: pytest.MonkeyPatch) -> FakeJwks:
    fake = FakeJwks()
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda client: fake.fetch_data(client))
    return fake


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
            "Start it with: docker compose -f infrastructure/docker-compose.yml up -d cart-db\n"
            f"({error.orig})",
        )
    finally:
        admin_engine.dispose()


def _alembic_config() -> Config:
    return Config(SERVICE_DIR / "alembic.ini")


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    _ensure_database_exists(TEST_DATABASE_URL)

    # Build the schema with the real migrations rather than create_all, so the tests also prove
    # the migrations work on PostgreSQL. alembic/env.py reads DATABASE_URL from the settings.
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
        monkeypatch.setenv("JWKS_URL", TEST_JWKS_URL)
        monkeypatch.setenv("CATALOG_URL", TEST_CATALOG_URL)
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
    if tables:
        with migrated_engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def alembic_config() -> Config:
    return _alembic_config()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def client(
    session_factory: sessionmaker[Session],
    fake_catalog: "FakeCatalog",
) -> Iterator[TestClient]:
    def override_get_db() -> Iterator[Session]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_catalog_client] = fake_catalog.client
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeCatalog:
    """Answers the cart's catalog requests in memory, and can pretend to be down or slow."""

    def __init__(self) -> None:
        self.products: dict[str, dict] = {}
        self.failure: Exception | int | None = None
        self.requests: list[httpx2.Request] = []

    def add(self, name: str = "Laptop", price: str = "999.90", active: bool = True) -> str:
        product_id = str(uuid7())
        self.products[product_id] = {
            "id": product_id,
            "sku": f"SKU-{len(self.products)}",
            "name": name,
            "price": price,
            "image_url": None,
            "is_active": active,
        }
        return product_id

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if isinstance(self.failure, Exception):
            raise self.failure
        if isinstance(self.failure, int):
            return httpx2.Response(self.failure, json={"detail": "boom"})

        assert request.url.path == "/products"
        wanted = request.url.params.get_list("ids")
        # Like the real catalog: inactive and unknown products are left out.
        items = [
            self.products[product_id]
            for product_id in wanted
            if product_id in self.products and self.products[product_id]["is_active"]
        ]
        return httpx2.Response(200, json={"items": items, "total": len(items)})

    def client(self) -> CatalogClient:
        http = httpx2.Client(base_url=TEST_CATALOG_URL, transport=httpx2.MockTransport(self.handle))
        return CatalogClient(http)


@pytest.fixture
def fake_catalog() -> FakeCatalog:
    return FakeCatalog()


@pytest.fixture
def user_headers() -> dict[str, str]:
    return bearer(make_token("customer"))
