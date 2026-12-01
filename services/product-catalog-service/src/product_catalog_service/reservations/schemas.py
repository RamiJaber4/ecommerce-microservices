from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from product_catalog_service.database.models import ReservationStatus


class ReservationItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UUID
    quantity: Annotated[int, Field(ge=1, le=10_000)]


class ReservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    items: Annotated[list[ReservationItemIn], Field(min_length=1, max_length=100)]

    @field_validator("items")
    @classmethod
    def _one_line_per_product(cls, items: list[ReservationItemIn]) -> list[ReservationItemIn]:
        # Merging silently would hide a bug in the caller; it should send one line per product.
        product_ids = [item.product_id for item in items]
        if len(set(product_ids)) != len(product_ids):
            raise ValueError("each product may appear only once")
        return items


class ReservationItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: UUID
    quantity: int


class ReservationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: UUID
    status: ReservationStatus
    expires_at: datetime
    items: list[ReservationItemOut]
    created_at: datetime
    updated_at: datetime
