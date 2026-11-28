from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from user_service.core.security import password_hasher
from user_service.database.models import User, UserRole
from user_service.users.registration.repository import UserRepository

PASSWORD = "correct-horse-battery"
PAYLOAD = {"email": "rami@example.com", "password": PASSWORD}


def count_users(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(User))


def test_register_returns_created_user_without_secrets(client: TestClient):
    response = client.post("/users", json=PAYLOAD)

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "rami@example.com"
    assert UUID(body["id"])
    assert "password" not in body
    assert "hashed_password" not in body


def test_register_persists_hashed_password_and_defaults(
    client: TestClient,
    session_factory: sessionmaker[Session],
):
    client.post("/users", json=PAYLOAD)

    with session_factory() as session:
        user = session.scalars(select(User)).one()

    assert user.hashed_password != PASSWORD
    assert password_hasher.verify(user.hashed_password, PASSWORD)
    assert user.role == UserRole.CUSTOMER
    assert user.is_active is True
    assert user.created_at is not None
    assert user.updated_at is not None


def test_role_is_stored_as_value_not_member_name(client: TestClient, engine: Engine):
    client.post("/users", json=PAYLOAD)

    with engine.connect() as connection:
        stored_role = connection.execute(text("SELECT role FROM users")).scalar_one()

    assert stored_role == "customer"


def test_email_is_normalized_before_saving(client: TestClient):
    response = client.post(
        "/users",
        json={"email": "Rami.Jaber@Example.COM", "password": PASSWORD},
    )

    assert response.status_code == 201
    assert response.json()["email"] == "rami.jaber@example.com"


def test_duplicate_email_returns_409(
    client: TestClient,
    session_factory: sessionmaker[Session],
):
    client.post("/users", json=PAYLOAD)

    response = client.post("/users", json=PAYLOAD)

    assert response.status_code == 409
    assert response.json() == {"detail": "Email is already registered"}
    assert count_users(session_factory) == 1


def test_duplicate_email_is_case_insensitive(client: TestClient):
    client.post("/users", json={"email": "Rami@Example.com", "password": PASSWORD})

    response = client.post("/users", json={"email": "rami@example.com", "password": PASSWORD})

    assert response.status_code == 409


def test_concurrent_duplicate_insert_returns_409(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
):
    client.post("/users", json=PAYLOAD)
    # Simulate the race: the existence check misses the row, so only the unique index catches it.
    monkeypatch.setattr(UserRepository, "get_by_email", lambda self, email: None)

    response = client.post("/users", json=PAYLOAD)

    assert response.status_code == 409
    assert count_users(session_factory) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "rami@example.com", "password": "short"},
        {"email": "rami@example.com", "password": "x" * 129},
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "rami@example.com"},
        {"password": PASSWORD},
        {},
    ],
)
def test_invalid_payload_returns_422(
    client: TestClient,
    session_factory: sessionmaker[Session],
    payload: dict,
):
    response = client.post("/users", json=payload)

    assert response.status_code == 422
    assert count_users(session_factory) == 0
