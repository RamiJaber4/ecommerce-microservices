from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from user_service.authentication.dependencies import CurrentUser
from user_service.database.models import User
from user_service.database.session import get_db
from user_service.users.profile.exceptions import IncorrectPasswordError, PasswordUnchangedError
from user_service.users.profile.schemas import PasswordChange, ProfileUpdate
from user_service.users.profile.service import ProfileService
from user_service.users.registration.schemas import UserResponse

router = APIRouter(prefix="/users/me", tags=["Profile"])


@router.get("", response_model=UserResponse)
def read_profile(current_user: CurrentUser) -> User:
    return current_user


@router.patch("", response_model=UserResponse)
def update_profile(
    changes: ProfileUpdate,
    current_user: CurrentUser,
    # get_db is cached per request, so this is the same session current_user was loaded with.
    db: Annotated[Session, Depends(get_db)],
) -> User:
    return ProfileService(db).update_profile(current_user, changes.model_dump(exclude_unset=True))


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    try:
        ProfileService(db).change_password(
            current_user,
            current_password=body.current_password,
            new_password=body.new_password,
        )
    except IncorrectPasswordError as error:
        # 400, not 401: the bearer token was fine, so this must not look like a logged-out
        # session to the client.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except PasswordUnchangedError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
