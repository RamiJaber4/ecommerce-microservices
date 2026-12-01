import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import generate_private_key_pem
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from pydantic import ValidationError

from user_service.core import generate_dev_key
from user_service.core.config import Settings, get_settings
from user_service.core.keys import InvalidSigningKeyError, load_signing_key

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


def test_settings_read_database_url_from_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:secret@localhost:5432/users")
    get_settings.cache_clear()

    try:
        assert get_settings().database_url == "postgresql+psycopg://user:secret@localhost:5432/users"
    finally:
        get_settings.cache_clear()


def test_private_key_is_required(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("JWT_PRIVATE_KEY")

    with pytest.raises(ValidationError, match="exactly one"):
        Settings(_env_file=None)


def test_private_key_and_key_file_are_mutually_exclusive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    monkeypatch.setenv("JWT_PRIVATE_KEY_FILE", str(tmp_path / "key.pem"))

    with pytest.raises(ValidationError, match="exactly one"):
        Settings(_env_file=None)


def test_private_key_can_be_read_from_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    pem = generate_private_key_pem()
    key_file = tmp_path / "key.pem"
    key_file.write_text(pem)
    monkeypatch.delenv("JWT_PRIVATE_KEY")
    monkeypatch.setenv("JWT_PRIVATE_KEY_FILE", str(key_file))

    assert Settings(_env_file=None).private_key_pem() == pem


def test_private_key_accepts_escaped_newlines(monkeypatch: pytest.MonkeyPatch):
    pem = generate_private_key_pem()
    monkeypatch.setenv("JWT_PRIVATE_KEY", pem.replace("\n", "\\n"))

    assert Settings(_env_file=None).private_key_pem() == pem


@pytest.mark.parametrize(
    "pem",
    [
        pytest.param("not a key", id="garbage"),
        pytest.param(
            rsa.generate_private_key(public_exponent=65537, key_size=1024)
            .private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
            .decode(),
            id="rsa-1024",
        ),
        pytest.param(
            ec.generate_private_key(ec.SECP256R1())
            .private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
            .decode(),
            id="not-rsa",
        ),
    ],
)
def test_unusable_private_key_is_rejected(pem: str):
    with pytest.raises(InvalidSigningKeyError):
        load_signing_key(pem)


def test_key_id_is_stable_for_the_same_key():
    pem = generate_private_key_pem()

    assert load_signing_key(pem).kid == load_signing_key(pem).kid
    assert load_signing_key(pem).kid != load_signing_key(generate_private_key_pem()).kid


def test_generate_dev_key_creates_a_usable_key_once(tmp_path: Path):
    path = tmp_path / "keys" / "jwt_private_key.pem"

    generate_dev_key.main(path)
    first = path.read_text()
    generate_dev_key.main(path)

    # Running it again must keep the existing key, or every issued token would become invalid.
    assert path.read_text() == first
    assert load_signing_key(first).private_key.key_size == 2048


def test_importing_app_does_not_require_database_url(tmp_path: Path):
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    env["PYTHONPATH"] = str(SRC_DIR)

    # Run from an empty directory so no local .env file can supply DATABASE_URL.
    result = subprocess.run(
        [sys.executable, "-c", "import user_service.main"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
