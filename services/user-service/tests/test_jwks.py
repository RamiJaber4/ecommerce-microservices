import jwt
from fastapi.testclient import TestClient

from user_service.core.keys import get_signing_key


def test_jwks_publishes_the_public_key_only(client: TestClient):
    response = client.get("/.well-known/jwks.json")

    assert response.status_code == 200
    assert "max-age" in response.headers["Cache-Control"]
    (key,) = response.json()["keys"]
    assert key["kty"] == "RSA"
    assert key["alg"] == "RS256"
    assert key["use"] == "sig"
    assert key["kid"] == get_signing_key().kid
    # RSA private members; none of them may ever leave the service.
    assert not {"d", "p", "q", "dp", "dq", "qi"} & key.keys()


def test_token_verifies_with_the_published_key(client: TestClient):
    """What another service does: pick the JWKS key by kid and verify with it alone."""
    client.post("/users", json={"email": "rami@example.com", "password": "correct-horse-battery"})
    token = client.post(
        "/auth/login",
        data={"username": "rami@example.com", "password": "correct-horse-battery"},
    ).json()["access_token"]
    keys = client.get("/.well-known/jwks.json").json()["keys"]

    kid = jwt.get_unverified_header(token)["kid"]
    jwk = next(key for key in keys if key["kid"] == kid)
    claims = jwt.decode(
        token,
        jwt.PyJWK(jwk).key,
        algorithms=["RS256"],
        issuer="user-service",
        audience="ecommerce",
    )

    assert claims["role"] == "customer"
