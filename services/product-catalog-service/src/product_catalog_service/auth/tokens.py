from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from uuid import UUID

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

from product_catalog_service.core.config import get_settings

ALGORITHM = "RS256"


class Role(StrEnum):
    CUSTOMER = "customer"
    ADMIN = "admin"


@dataclass(frozen=True)
class Principal:
    """The caller, as stated by a verified access token."""

    user_id: UUID
    role: Role


class InvalidTokenError(Exception):
    pass


class KeySetUnavailableError(Exception):
    """The User Service's JWKS could not be fetched; the token may well be valid."""


@lru_cache
def get_jwk_client() -> PyJWKClient:
    settings = get_settings()
    return PyJWKClient(
        settings.jwks_url,
        # Keys are reused for jwks_cache_seconds, so verifying a token normally needs no
        # network call. A token with an unknown kid triggers one refetch (a rotated key), and
        # the cooldown stops forged kids from turning into a flood of requests to the User
        # Service.
        cache_jwk_set=True,
        lifespan=settings.jwks_cache_seconds,
        cooldown_duration=30,
        timeout=5,
    )


def verify_access_token(token: str) -> Principal:
    settings = get_settings()
    try:
        signing_key = get_jwk_client().get_signing_key_from_jwt(token)
    except PyJWKClientConnectionError as error:
        raise KeySetUnavailableError() from error
    except jwt.PyJWTError as error:
        # A malformed token, or a kid the User Service does not publish.
        raise InvalidTokenError() from error

    try:
        claims = jwt.decode(
            token,
            signing_key.key,
            # Pinned, never taken from the token, so it cannot pick "none" or HS256.
            algorithms=[ALGORITHM],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["iss", "aud", "sub", "role", "exp", "iat"]},
        )
        return Principal(user_id=UUID(claims["sub"]), role=Role(claims["role"]))
    except (jwt.PyJWTError, ValueError) as error:
        # ValueError covers a "sub" that is not a UUID and an unknown role.
        raise InvalidTokenError() from error
