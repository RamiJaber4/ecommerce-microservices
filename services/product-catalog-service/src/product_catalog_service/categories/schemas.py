from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

CategoryName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
# Lower-case words joined by single hyphens, e.g. "smart-phones". Normalized before the pattern
# is checked (StringConstraints checks the pattern before its own to_lower).
Slug = Annotated[
    str,
    BeforeValidator(lambda value: value.strip().lower() if isinstance(value, str) else value),
    StringConstraints(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$"),
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]


class CategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: CategoryName
    slug: Slug
    description: Description | None = None


class CategoryUpdate(BaseModel):
    # Partial update: omitted fields are kept. Unknown fields are an error, not ignored.
    model_config = ConfigDict(extra="forbid")

    # Defaults are not validated, so a field may be omitted, but an explicit null for a required
    # column fails validation (a 422) instead of reaching the database.
    name: CategoryName = Field(default=None)
    slug: Slug = Field(default=None)
    # Optional column: null clears it.
    description: Description | None = None


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime
    updated_at: datetime
