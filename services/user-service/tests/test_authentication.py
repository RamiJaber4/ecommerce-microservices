import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
import pytest
from argon2 import PasswordHasher
from conftest import generate_private_key_pem
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from uuid6 import uuid7

from user_service.core.keys import get_signing_key, load_signing_key
from user_service.core.security import password_hasher
from user_service.database.models import User

EMAIL = "rami@example.com"
PASSWORD = "correct-horse-battery"


@pytest.fixture
def registered_user(client: TestClient) -> dict:
    response = client.post("/users", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 201
    return response.json()


def login(client: TestClient, email: str = EMAIL, password: str = PASSWORD):
    return client.post("/auth/login", data={"username": email, "password": password})


def public_key():
    return get_signing_key().public_key


def make_token(key=None, algorithm: str = "RS256", **overrides) -> str:
    """A correctly signed token; pass a claim as None to leave it out."""
    now = datetime.now(UTC)
    claims = {
        "iss": "user-service",
        "aud": "ecommerce",
        "sub": str(uuid7()),
        "role": "customer",
        "ver": 0,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(overrides)
    claims = {name: value for name, value in claims.items() if value is not None}
    if key is None and algorithm != "none":
        key = get_signing_key().private_key
    return jwt.encode(claims, key, algorithm=algorithm)


def get_me(client: TestClient, token: str):
    return client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})


def set_user_field(session_factory: sessionmaker[Session], **values) -> None:
    with session_factory() as session:
        user = session.scalars(select(User)).one()
        for name, value in values.items():
            setattr(user, name, value)
        session.commit()


# --- login ---------------------------------------------------------------------------------


def test_login_returns_bearer_token_for_user(client: TestClient, registered_user: dict):
    response = login(client)

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"

    header = jwt.get_unverified_header(body["access_token"])
    assert header["alg"] == "RS256"
    assert header["kid"] == get_signing_key().kid

    claims = jwt.decode(
        body["access_token"],
        public_key(),
        algorithms=["RS256"],
        issuer="user-service",
        audience="ecommerce",
    )
    assert UUID(claims["sub"]) == UUID(registered_user["id"])
    assert claims["role"] == "customer"
    assert claims["ver"] == 0
    assert claims["exp"] > claims["iat"]


def test_login_email_is_case_insensitive(client: TestClient, registered_user: dict):
    assert login(client, email="  Rami@Example.COM ").status_code == 200


@pytest.mark.parametrize(
    ("email", "password"),
    [
        (EMAIL, "wrong-password"),
        ("nobody@example.com", PASSWORD),
    ],
)
def test_bad_credentials_get_the_same_401(
    client: TestClient,
    registered_user: dict,
    email: str,
    password: str,
):
    response = login(client, email=email, password=password)

    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_inactive_user_cannot_log_in(
    client: TestClient,
    registered_user: dict,
    session_factory: sessionmaker[Session],
):
    set_user_field(session_factory, is_active=False)

    response = login(client)

    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}


def test_login_upgrades_outdated_password_hash(
    client: TestClient,
    registered_user: dict,
    session_factory: sessionmaker[Session],
):
    weak_hash = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    set_user_field(session_factory, hashed_password=weak_hash)

    assert login(client).status_code == 200

    with session_factory() as session:
        new_hash = session.scalars(select(User)).one().hashed_password
    assert new_hash != weak_hash
    assert not password_hasher.check_needs_rehash(new_hash)
    assert password_hasher.verify(new_hash, PASSWORD)


def test_login_requires_form_fields(client: TestClient):
    assert client.post("/auth/login", data={}).status_code == 422


# --- /auth/me ------------------------------------------------------------------------------


def test_me_returns_current_user(client: TestClient, registered_user: dict):
    token = login(client).json()["access_token"]

    response = get_me(client, token)

    assert response.status_code == 200
    assert response.json() == registered_user


def test_me_without_token_returns_401(client: TestClient):
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_me_with_expired_token_returns_401(client: TestClient, registered_user: dict):
    past = datetime.now(UTC) - timedelta(hours=1)
    token = make_token(sub=registered_user["id"], iat=past, exp=past + timedelta(minutes=5))

    assert get_me(client, token).status_code == 401


def hs256_signed_with_public_key(sub: str) -> str:
    """The classic algorithm-confusion forgery: HMAC keyed with the (public) RSA key's PEM."""
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "iss": "user-service",
        "aud": "ecommerce",
        "sub": sub,
        "role": "admin",
        "ver": 0,
        "iat": now,
        "exp": now + 300,
    }
    pem = public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)

    def b64(data: bytes) -> bytes:
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    signing_input = b64(json.dumps(header).encode()) + b"." + b64(json.dumps(payload).encode())
    signature = hmac.new(pem, signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + b64(signature)).decode()


@pytest.mark.parametrize(
    "build_token",
    [
        pytest.param(lambda sub: "not-a-jwt", id="garbage"),
        pytest.param(
            lambda sub: make_token(
                key=load_signing_key(generate_private_key_pem()).private_key, sub=sub
            ),
            id="wrong-key",
        ),
        pytest.param(
            # An unsigned token: accepted only by servers that let the token pick its algorithm.
            lambda sub: make_token(key=None, algorithm="none", sub=sub),
            id="alg-none",
        ),
        pytest.param(hs256_signed_with_public_key, id="hs256-with-public-key"),
        pytest.param(lambda sub: make_token(sub=sub, iss="someone-else"), id="wrong-issuer"),
        pytest.param(lambda sub: make_token(sub=sub, aud="another-system"), id="wrong-audience"),
        pytest.param(lambda sub: make_token(sub=sub, iss=None), id="missing-issuer"),
        pytest.param(lambda sub: make_token(sub=sub, aud=None), id="missing-audience"),
        pytest.param(lambda sub: make_token(sub="not-a-uuid"), id="sub-not-uuid"),
        pytest.param(lambda sub: make_token(sub=sub, exp=None), id="missing-exp"),
        pytest.param(lambda sub: make_token(sub=sub, ver=None), id="missing-ver"),
        pytest.param(lambda sub: make_token(sub=sub, ver="0"), id="ver-not-int"),
    ],
)
def test_me_with_invalid_token_returns_401(
    client: TestClient,
    registered_user: dict,
    build_token,
):
    # Built for a user that exists, so the 401 comes from the token itself. Tokens are built
    # inside the test, after the settings fixture has set the key.
    assert get_me(client, build_token(registered_user["id"])).status_code == 401


def test_me_with_well_formed_token_for_existing_user_returns_200(
    client: TestClient,
    registered_user: dict,
):
    # The control for the test above: make_token without overrides is accepted.
    assert get_me(client, make_token(sub=registered_user["id"])).status_code == 200


def test_me_for_deleted_user_returns_401(client: TestClient):
    # Correctly signed, but for an id that does not exist.
    assert get_me(client, make_token()).status_code == 401


def test_me_for_deactivated_user_returns_401(
    client: TestClient,
    registered_user: dict,
    session_factory: sessionmaker[Session],
):
    token = login(client).json()["access_token"]
    set_user_field(session_factory, is_active=False)

    assert get_me(client, token).status_code == 401
