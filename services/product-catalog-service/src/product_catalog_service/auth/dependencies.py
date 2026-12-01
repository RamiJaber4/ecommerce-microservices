from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from product_catalog_service.auth.tokens import (
    InvalidTokenError,
    KeySetUnavailableError,
    Principal,
    Role,
    verify_access_token,
)

# Tokens come from the User Service's /auth/login. In /docs, paste one into "Authorize".
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Principal:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    try:
        # Trusted until it expires: unlike the User Service, this service does not look the
        # user up on every request (see ADR 002).
        return verify_access_token(credentials.credentials)
    except InvalidTokenError as error:
        raise unauthorized from error
    except KeySetUnavailableError as error:
        # Not the client's fault, so not a 401 that would make it drop a valid token.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is temporarily unavailable",
        ) from error


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]


def get_optional_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Principal | None:
    """For public endpoints that show more to some callers. No token means anonymous, but a
    token that is present and invalid is still a 401, never silently treated as anonymous."""
    if credentials is None:
        return None
    return get_current_principal(credentials)


OptionalPrincipal = Annotated[Principal | None, Depends(get_optional_principal)]


def is_admin(principal: Principal | None) -> bool:
    return principal is not None and principal.role is Role.ADMIN


def require_admin(principal: CurrentPrincipal) -> Principal:
    if principal.role is not Role.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return principal


AdminPrincipal = Annotated[Principal, Depends(require_admin)]
