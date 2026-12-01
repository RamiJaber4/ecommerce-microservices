from typing import Any

from sqlalchemy.orm import Session

from user_service.core.security import hash_password, verify_password
from user_service.database.models import User
from user_service.users.profile.exceptions import IncorrectPasswordError, PasswordUnchangedError


class ProfileService:
    def __init__(self, session: Session):
        self.session = session

    def update_profile(self, user: User, changes: dict[str, Any]) -> User:
        """Apply only the fields the client sent; `changes` comes from model_dump(exclude_unset)."""
        for field, value in changes.items():
            setattr(user, field, value)

        self.session.commit()
        self.session.refresh(user)
        return user

    def change_password(self, user: User, current_password: str, new_password: str) -> None:
        # Asking for the current password means a stolen access token alone cannot be used to
        # take the account over.
        if not verify_password(user.hashed_password, current_password):
            raise IncorrectPasswordError()

        if verify_password(user.hashed_password, new_password):
            raise PasswordUnchangedError()

        user.hashed_password = hash_password(new_password)
        # Invalidates every access token issued so far, including the one used for this request.
        user.token_version += 1
        self.session.commit()
