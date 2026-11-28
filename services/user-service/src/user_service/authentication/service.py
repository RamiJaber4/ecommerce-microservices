from sqlalchemy.orm import Session

from user_service.authentication.exceptions import InvalidCredentialsError
from user_service.core.email import normalize_email
from user_service.core.security import (
    hash_password,
    password_needs_rehash,
    verify_dummy_password,
    verify_password,
)
from user_service.database.models import User
from user_service.users.registration.repository import UserRepository


class AuthenticationService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = UserRepository(session)

    def authenticate(self, email: str, password: str) -> User:
        user = self.repository.get_by_email(normalize_email(email))

        if user is None:
            verify_dummy_password(password)
            raise InvalidCredentialsError()

        if not verify_password(user.hashed_password, password):
            raise InvalidCredentialsError()

        if not user.is_active:
            raise InvalidCredentialsError()

        if password_needs_rehash(user.hashed_password):
            # The plain password is only available at login, so this is the moment to upgrade a
            # hash made with older Argon2 parameters.
            user.hashed_password = hash_password(password)
            self.session.commit()

        return user
