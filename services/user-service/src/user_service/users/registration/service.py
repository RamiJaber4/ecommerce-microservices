from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from user_service.core.email import normalize_email
from user_service.core.security import hash_password
from user_service.database.models import User
from user_service.users.registration.exceptions import EmailAlreadyRegisteredError
from user_service.users.registration.repository import UserRepository


class UserService:

    def __init__(self, session: Session):
        self.session = session
        self.repository = UserRepository(session)

    def register_user(self, email: str, password: str, full_name: str | None = None) -> User:
        email = normalize_email(email)

        if self.repository.get_by_email(email):
            raise EmailAlreadyRegisteredError()

        hashed_password = hash_password(password)

        try:
            user = self.repository.create(
                email=email,
                hashed_password=hashed_password,
                full_name=full_name,
            )

            self.session.commit()
            self.session.refresh(user)

            return user

        except IntegrityError as error:
            # A concurrent request can insert the same email between the lookup above and the
            # INSERT; the unique index on users.email is the real guard, so map it to a conflict.
            self.session.rollback()
            raise EmailAlreadyRegisteredError() from error

        except Exception:
            self.session.rollback()
            raise
