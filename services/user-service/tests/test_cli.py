import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from user_service.cli import main
from user_service.database.models import User, UserRole

EMAIL = "rami@example.com"
PASSWORD = "correct-horse-battery"


@pytest.fixture
def token(client: TestClient) -> str:
    client.post("/users", json={"email": EMAIL, "password": PASSWORD})
    return client.post("/auth/login", data={"username": EMAIL, "password": PASSWORD}).json()[
        "access_token"
    ]


def stored_user(session_factory: sessionmaker[Session]) -> User:
    with session_factory() as session:
        return session.scalars(select(User)).one()


def test_set_role_promotes_user_and_revokes_old_tokens(
    client: TestClient,
    token: str,
    session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
):
    # The email is normalized like everywhere else.
    assert main(["set-role", "  Rami@Example.com ", "admin"]) == 0

    assert stored_user(session_factory).role == UserRole.ADMIN
    assert "rami@example.com is now admin" in capsys.readouterr().out
    # The old token still says "customer", so it no longer works.
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_set_role_to_current_role_keeps_tokens(
    client: TestClient,
    token: str,
    session_factory: sessionmaker[Session],
):
    assert main(["set-role", EMAIL, "customer"]) == 0

    assert stored_user(session_factory).token_version == 0
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_set_role_for_unknown_email_fails(
    session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
):
    assert main(["set-role", "nobody@example.com", "admin"]) == 1
    assert "No user with email" in capsys.readouterr().err


def test_set_role_rejects_unknown_role():
    with pytest.raises(SystemExit) as exit_info:
        main(["set-role", EMAIL, "superuser"])

    assert exit_info.value.code == 2
