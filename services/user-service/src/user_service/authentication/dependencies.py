from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from user_service.authentication.tokens import InvalidTokenError, decode_access_token
from user_service.database.models import User
from user_service.database.session import get_db
from user_service.users.registration.repository import UserRepository

# Reads "Authorization: Bearer <token>"; tokenUrl also wires up the "Authorize" button in /docs.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        claims = decode_access_token(token)
    except InvalidTokenError as error:
        raise unauthorized from error

    # A valid signature is not enough: since the token was issued the account may have been
    # deleted or deactivated, or its password changed (which bumps token_version).
    user = UserRepository(db).get_by_id(claims.user_id)
    if user is None or not user.is_active or user.token_version != claims.token_version:
        raise unauthorized

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
