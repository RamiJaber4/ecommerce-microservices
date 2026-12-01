from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from user_service.core.config import get_settings
from user_service.database.models import User


class InvalidTokenError(Exception):
    pass


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: UUID
    token_version: int


def create_access_token(user: User) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    claims = {
        "sub": str(user.id),
        # Lets other services authorize by role without calling the User Service on every request.
        "role": user.role.value,
        "ver": user.token_version,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> AccessTokenClaims:
    """Return the verified claims the User Service relies on, or raise InvalidTokenError."""
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret_key,
            # Pinning the accepted algorithm stops a forged token from choosing its own,
            # such as "none" (no signature at all).
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "ver", "exp", "iat"]},
        )
        token_version = claims["ver"]
        # bool is a subclass of int, so reject it explicitly.
        if not isinstance(token_version, int) or isinstance(token_version, bool):
            raise ValueError("ver must be an integer")
        return AccessTokenClaims(user_id=UUID(claims["sub"]), token_version=token_version)
    except (jwt.InvalidTokenError, ValueError) as error:
        # jwt.InvalidTokenError covers bad signatures, expiry and malformed tokens;
        # ValueError covers a "sub" that is not a UUID and a non-integer "ver".
        raise InvalidTokenError() from error
