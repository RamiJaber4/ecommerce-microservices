from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from user_service.authentication.dependencies import CurrentUser
from user_service.authentication.exceptions import InvalidCredentialsError
from user_service.authentication.schemas import TokenResponse
from user_service.authentication.service import AuthenticationService
from user_service.authentication.tokens import create_access_token
from user_service.database.models import User
from user_service.database.session import get_db
from user_service.users.registration.schemas import UserResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse)
def login(
    # The OAuth2 password flow sends form fields, not JSON; the email goes in "username".
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        user = AuthenticationService(db).authenticate(
            email=form_data.username,
            password=form_data.password,
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    return TokenResponse(access_token=create_access_token(user))


@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: CurrentUser) -> User:
    return current_user
