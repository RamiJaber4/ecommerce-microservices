from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    TypeAdapter,
    UrlConstraints,
)

# Upper-cased so "ab-100" and "AB-100" cannot become two different products. Normalized before
# the pattern is checked (StringConstraints checks the pattern before its own to_upper).
Sku = Annotated[
    str,
    BeforeValidator(lambda value: value.strip().upper() if isinstance(value, str) else value),
    StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Z0-9][A-Z0-9._-]*$"),
]
ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
# Decimal end to end: JSON carries it as a string ("19.99"), so it never passes through a float.
Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]

_http_url = TypeAdapter(
    Annotated[HttpUrl, UrlConstraints(max_length=2048, allowed_schemes=["http", "https"])]
)
# Validated as an http(s) URL, then kept as the normalized string the database stores.
ImageUrl = Annotated[str, AfterValidator(lambda value: str(_http_url.validate_python(value)))]


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: Sku
    name: ProductName
    description: Description | None = None
    price: Price
    image_url: ImageUrl | None = None
    category_id: UUID
    is_active: bool = True


class ProductUpdate(BaseModel):
    # Partial update; omitted fields are kept. The SKU is deliberately not editable: other
    # systems (orders, warehouses) identify the product by it.
    model_config = ConfigDict(extra="forbid")

    # Required columns: may be omitted, but an explicit null is a 422.
    name: ProductName = Field(default=None)
    price: Price = Field(default=None)
    category_id: UUID = Field(default=None)
    is_active: bool = Field(default=None)
    # Optional columns: null clears them.
    description: Description | None = None
    image_url: ImageUrl | None = None


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku: str
    name: str
    description: str | None
    price: Decimal
    image_url: str | None
    category_id: UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProductPage(BaseModel):
    items: list[ProductResponse]
    total: int
    limit: int
    offset: int
