from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

password_hasher = PasswordHasher()

# Verified against when the email is unknown, so a login for a missing account takes as long as
# one with a wrong password and response timing does not reveal which emails are registered.
_DUMMY_HASH = password_hasher.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(hashed_password: str, password: str) -> bool:
    try:
        return password_hasher.verify(hashed_password, password)
    except (VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def password_needs_rehash(hashed_password: str) -> bool:
    # True when the hash was made with older Argon2 parameters than the current defaults.
    return password_hasher.check_needs_rehash(hashed_password)
