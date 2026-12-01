from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from shopping_cart_service.database.models import MAX_QUANTITY_PER_ITEM


class SetQuantity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Annotated[int, Field(ge=1, le=MAX_QUANTITY_PER_ITEM)]


class CartProduct(BaseModel):
    """The product as the catalog describes it right now."""

    sku: str
    name: str
    price: Decimal
    image_url: str | None


class CartLine(BaseModel):
    product_id: UUID
    quantity: int
    added_at: datetime
    # True: for sale, priced below. False: no longer for sale (remove it to check out).
    # None: unknown, because the catalog could not be reached.
    available: bool | None
    product: CartProduct | None
    line_total: Decimal | None


class CartResponse(BaseModel):
    items: list[CartLine]
    total_quantity: int
    # Sum of the lines that have a price. Indicative only: the order is priced at checkout.
    subtotal: Decimal
    # False when some line has no price (unavailable product or unreachable catalog), so the
    # client knows the subtotal does not cover the whole cart.
    pricing_complete: bool
