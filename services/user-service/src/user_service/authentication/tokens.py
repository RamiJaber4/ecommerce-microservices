from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from user_service.core.config import get_settings
from user_service.core.keys import ALGORITHM, get_signing_key
from user_service.database.models import User


class InvalidTokenError(Exception):
    pass


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: UUID
    token_version: int


def create_access_token(user: User) -> str:
    settings = get_settings()
    signing_key = get_signing_key()
    now = datetime.now(UTC)
    claims = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": str(user.id),
        # Lets other services authorize by role without calling the User Service on every request.
        "role": user.role.value,
        "ver": user.token_version,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(
        claims,
        signing_key.private_key,
        algorithm=ALGORITHM,
        headers={"kid": signing_key.kid},
    )


def decode_access_token(token: str) -> AccessTokenClaims:
    """Return the verified claims the User Service relies on, or raise InvalidTokenError."""
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            get_signing_key().public_key,
            # Pinning the accepted algorithm stops a forged token from choosing its own, such as
            # "none" (no signature) or HS256 keyed with the public key.
            algorithms=[ALGORITHM],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["iss", "aud", "sub", "ver", "exp", "iat"]},
        )
        token_version = claims["ver"]
        # bool is a subclass of int, so reject it explicitly.
        if not isinstance(token_version, int) or isinstance(token_version, bool):
            raise ValueError("ver must be an integer")
        return AccessTokenClaims(user_id=UUID(claims["sub"]), token_version=token_version)
    except (jwt.InvalidTokenError, ValueError) as error:
        # jwt.InvalidTokenError covers bad signatures, expiry, wrong issuer/audience and malformed
        # tokens; ValueError covers a "sub" that is not a UUID and a non-integer "ver".
        raise InvalidTokenError() from error
