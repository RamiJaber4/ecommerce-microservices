import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from user_service.core.security import password_hasher
from user_service.database.models import User, UserRole

EMAIL = "rami@example.com"
PASSWORD = "correct-horse-battery"
NEW_PASSWORD = "staple-battery-horse"


@pytest.fixture
def token(client: TestClient) -> str:
    assert client.post("/users", json={"email": EMAIL, "password": PASSWORD}).status_code == 201
    return login(client).json()["access_token"]


def login(client: TestClient, password: str = PASSWORD):
    return client.post("/auth/login", data={"username": EMAIL, "password": password})


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def stored_user(session_factory: sessionmaker[Session]) -> User:
    with session_factory() as session:
        return session.scalars(select(User)).one()


def change_password(client: TestClient, token: str, current: str, new: str):
    return client.put(
        "/users/me/password",
        json={"current_password": current, "new_password": new},
        headers=auth(token),
    )


# --- registration with a name ---------------------------------------------------------------


def test_register_with_full_name(client: TestClient):
    response = client.post(
        "/users",
        json={"email": EMAIL, "password": PASSWORD, "full_name": "  Rami Jaber  "},
    )

    assert response.status_code == 201
    assert response.json()["full_name"] == "Rami Jaber"


def test_register_without_full_name_returns_null(client: TestClient):
    response = client.post("/users", json={"email": EMAIL, "password": PASSWORD})

    assert response.json()["full_name"] is None


# --- GET / PATCH /users/me ------------------------------------------------------------------


def test_read_profile(client: TestClient, token: str):
    response = client.get("/users/me", headers=auth(token))

    assert response.status_code == 200
    assert response.json()["email"] == EMAIL


def test_update_full_name(
    client: TestClient,
    token: str,
    session_factory: sessionmaker[Session],
):
    response = client.patch("/users/me", json={"full_name": "Rami Jaber"}, headers=auth(token))

    assert response.status_code == 200
    assert response.json()["full_name"] == "Rami Jaber"
    assert stored_user(session_factory).full_name == "Rami Jaber"


def test_null_clears_full_name_and_empty_body_changes_nothing(client: TestClient, token: str):
    def patch(payload: dict) -> str | None:
        return client.patch("/users/me", json=payload, headers=auth(token)).json()["full_name"]

    patch({"full_name": "Rami Jaber"})

    assert patch({}) == "Rami Jaber"
    assert patch({"full_name": None}) is None


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"full_name": "   "}, id="blank-name"),
        pytest.param({"full_name": "x" * 101}, id="name-too-long"),
        pytest.param({"email": "other@example.com"}, id="email-not-editable"),
        pytest.param({"role": "admin"}, id="role-not-editable"),
    ],
)
def test_invalid_profile_update_returns_422(
    client: TestClient,
    token: str,
    session_factory: sessionmaker[Session],
    payload: dict,
):
    response = client.patch("/users/me", json=payload, headers=auth(token))

    assert response.status_code == 422
    user = stored_user(session_factory)
    assert user.email == EMAIL
    assert user.role == UserRole.CUSTOMER


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/users/me"), ("PATCH", "/users/me"), ("PUT", "/users/me/password")],
)
def test_profile_endpoints_require_token(client: TestClient, method: str, path: str):
    assert client.request(method, path, json={}).status_code == 401


# --- PUT /users/me/password -----------------------------------------------------------------


def test_change_password(
    client: TestClient,
    token: str,
    session_factory: sessionmaker[Session],
):
    response = change_password(client, token, PASSWORD, NEW_PASSWORD)

    assert response.status_code == 204
    assert password_hasher.verify(stored_user(session_factory).hashed_password, NEW_PASSWORD)
    assert login(client, password=PASSWORD).status_code == 401
    assert login(client, password=NEW_PASSWORD).status_code == 200


def test_change_password_revokes_existing_tokens(client: TestClient, token: str):
    change_password(client, token, PASSWORD, NEW_PASSWORD)

    assert client.get("/users/me", headers=auth(token)).status_code == 401

    new_token = login(client, password=NEW_PASSWORD).json()["access_token"]
    assert client.get("/users/me", headers=auth(new_token)).status_code == 200


def test_wrong_current_password_returns_400_and_keeps_password(
    client: TestClient,
    token: str,
    session_factory: sessionmaker[Session],
):
    response = change_password(client, token, "wrong-password", NEW_PASSWORD)

    assert response.status_code == 400
    assert response.json() == {"detail": "Current password is incorrect"}
    assert password_hasher.verify(stored_user(session_factory).hashed_password, PASSWORD)
    # The token is still valid because nothing changed.
    assert client.get("/users/me", headers=auth(token)).status_code == 200


def test_new_password_equal_to_current_returns_400(client: TestClient, token: str):
    response = change_password(client, token, PASSWORD, PASSWORD)

    assert response.status_code == 400
    assert client.get("/users/me", headers=auth(token)).status_code == 200


def test_too_short_new_password_returns_422(client: TestClient, token: str):
    assert change_password(client, token, PASSWORD, "short").status_code == 422
