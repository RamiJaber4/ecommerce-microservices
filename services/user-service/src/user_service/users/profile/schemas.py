from pydantic import BaseModel, ConfigDict

from user_service.users.registration.schemas import FullName, Password


class ProfileUpdate(BaseModel):
    # Unknown fields are an error rather than silently ignored, so a client that tries to change
    # "email" or "role" here learns that it cannot.
    model_config = ConfigDict(extra="forbid")

    # Partial update: a field left out is unchanged, while an explicit null clears it.
    full_name: FullName | None = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: Password
