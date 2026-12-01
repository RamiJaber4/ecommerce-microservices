from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
    field_validator,
)

from product_catalog_service.database.models import StockMovementKind

MAX_ADJUSTMENT = 1_000_000


class InventoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: UUID
    quantity_on_hand: int
    quantity_reserved: int
    updated_at: datetime

    @computed_field
    @property
    def quantity_available(self) -> int:
        return self.quantity_on_hand - self.quantity_reserved


class StockAdjustment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Positive for a delivery, negative for damage, loss or a stock-count correction.
    delta: Annotated[int, Field(ge=-MAX_ADJUSTMENT, le=MAX_ADJUSTMENT)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None

    @field_validator("delta")
    @classmethod
    def _not_zero(cls, delta: int) -> int:
        if delta == 0:
            raise ValueError("delta must not be zero")
        return delta


class StockMovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: StockMovementKind
    delta: int
    quantity_on_hand_after: int
    note: str | None
    created_by: UUID | None
    created_at: datetime
