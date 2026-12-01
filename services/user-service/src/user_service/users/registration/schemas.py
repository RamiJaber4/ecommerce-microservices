from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, StringConstraints

Password = Annotated[str, Field(min_length=8, max_length=128)]

# Surrounding whitespace is dropped first, so "   " is rejected as empty rather than stored.
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class UserCreate(BaseModel):
    email: EmailStr
    password: Password
    full_name: FullName | None = None


class UserResponse(BaseModel):
    id: UUID
    email: EmailStr
    full_name: str | None
