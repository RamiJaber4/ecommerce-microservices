import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from conftest import (
    SIGNING_KEY,
    FakeJwks,
    bearer,
    generate_private_key,
    make_token,
    public_jwks,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientConnectionError

from product_catalog_service.auth.dependencies import AdminPrincipal, CurrentPrincipal

# A throwaway app exercising the dependencies on their own, before any real endpoint uses them.
probe_app = FastAPI()


@probe_app.get("/whoami")
def whoami(principal: CurrentPrincipal) -> dict:
    return {"user_id": str(principal.user_id), "role": principal.role.value}


@probe_app.get("/admin-only")
def admin_only(principal: AdminPrincipal) -> dict:
    return {"ok": True}


@pytest.fixture
def probe() -> TestClient:
    return TestClient(probe_app)


def hs256_signed_with_public_key() -> str:
    """The algorithm-confusion forgery: HMAC keyed with the published RSA public key."""
    header = {"alg": "HS256", "typ": "JWT", "kid": "test-key"}
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "iss": "user-service",
        "aud": "ecommerce",
        "sub": "0190f0f0-0000-7000-8000-000000000000",
        "role": "admin",
        "iat": now,
        "exp": now + 300,
    }
    pem = SIGNING_KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)

    def b64(data: bytes) -> bytes:
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    signing_input = b64(json.dumps(header).encode()) + b"." + b64(json.dumps(payload).encode())
    signature = hmac.new(pem, signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + b64(signature)).decode()


def test_valid_token_identifies_the_caller(probe: TestClient):
    user_id = "0190f0f0-0000-7000-8000-000000000001"

    response = probe.get("/whoami", headers=bearer(make_token(sub=user_id)))

    assert response.status_code == 200
    assert response.json() == {"user_id": user_id, "role": "customer"}
    UUID(response.json()["user_id"])


def test_missing_token_returns_401(probe: TestClient):
    response = probe.get("/whoami")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "build_token",
    [
        pytest.param(lambda: "not-a-jwt", id="garbage"),
        pytest.param(lambda: make_token(key=generate_private_key()), id="wrong-key"),
        pytest.param(lambda: make_token(kid="unknown-kid"), id="unknown-kid"),
        pytest.param(lambda: make_token(kid=None), id="no-kid"),
        pytest.param(lambda: make_token(key=None, algorithm="none"), id="alg-none"),
        pytest.param(hs256_signed_with_public_key, id="hs256-with-public-key"),
        pytest.param(
            lambda: make_token(
                iat=datetime.now(UTC) - timedelta(hours=1),
                exp=datetime.now(UTC) - timedelta(minutes=30),
            ),
            id="expired",
        ),
        pytest.param(lambda: make_token(iss="someone-else"), id="wrong-issuer"),
        pytest.param(lambda: make_token(aud="another-system"), id="wrong-audience"),
        pytest.param(lambda: make_token(sub="not-a-uuid"), id="sub-not-uuid"),
        pytest.param(lambda: make_token(role="superuser"), id="unknown-role"),
        pytest.param(lambda: make_token(role=None), id="missing-role"),
        pytest.param(lambda: make_token(exp=None), id="missing-exp"),
    ],
)
def test_invalid_token_returns_401(probe: TestClient, build_token):
    response = probe.get("/whoami", headers=bearer(build_token()))

    assert response.status_code == 401


def test_customer_is_forbidden_from_admin_endpoints(probe: TestClient):
    response = probe.get("/admin-only", headers=bearer(make_token("customer")))

    assert response.status_code == 403
    assert response.json() == {"detail": "Admin role required"}


def test_admin_can_reach_admin_endpoints(probe: TestClient):
    assert probe.get("/admin-only", headers=bearer(make_token("admin"))).status_code == 200


def test_admin_endpoint_without_token_is_401_not_403(probe: TestClient):
    assert probe.get("/admin-only").status_code == 401


def test_key_set_is_cached_between_requests(probe: TestClient, fake_jwks: FakeJwks):
    for _ in range(5):
        assert probe.get("/whoami", headers=bearer(make_token())).status_code == 200

    assert fake_jwks.fetches == 1


def test_rotated_key_is_picked_up_by_refetching(probe: TestClient, fake_jwks: FakeJwks):
    assert probe.get("/whoami", headers=bearer(make_token())).status_code == 200

    # The User Service starts signing with a new key and publishes it under a new kid.
    new_key = generate_private_key()
    fake_jwks.key_set = public_jwks(new_key, kid="rotated-key")

    token = make_token(key=new_key, kid="rotated-key")
    assert probe.get("/whoami", headers=bearer(token)).status_code == 200
    assert fake_jwks.fetches == 2


def test_unreachable_key_set_returns_503(probe: TestClient, fake_jwks: FakeJwks):
    fake_jwks.error = PyJWKClientConnectionError("connection refused")

    response = probe.get("/whoami", headers=bearer(make_token()))

    # A 401 would tell the client its (valid) token is bad and make it log the user out.
    assert response.status_code == 503
