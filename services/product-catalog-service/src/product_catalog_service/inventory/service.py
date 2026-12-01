from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from product_catalog_service.database.models import InventoryItem, StockMovement, StockMovementKind
from product_catalog_service.inventory.exceptions import (
    InsufficientStockError,
    InventoryNotFoundError,
)


class InventoryService:
    def __init__(self, session: Session):
        self.session = session

    def get(self, product_id: UUID) -> InventoryItem:
        item = self.session.get(InventoryItem, product_id)
        if item is None:
            raise InventoryNotFoundError()
        return item

    def adjust(
        self,
        product_id: UUID,
        delta: int,
        note: str | None,
        admin_id: UUID,
    ) -> InventoryItem:
        # One conditional UPDATE instead of read-modify-write: PostgreSQL locks the row for it,
        # so two concurrent adjustments both apply and neither can push stock below what is
        # reserved. No row matched means the product is unknown or the stock is insufficient.
        result = self.session.execute(
            update(InventoryItem)
            .where(
                InventoryItem.product_id == product_id,
                InventoryItem.quantity_on_hand + delta >= InventoryItem.quantity_reserved,
            )
            .values(quantity_on_hand=InventoryItem.quantity_on_hand + delta)
            .returning(InventoryItem.quantity_on_hand)
        )
        on_hand_after = result.scalar_one_or_none()

        if on_hand_after is None:
            self.session.rollback()
            if self.session.get(InventoryItem, product_id) is None:
                raise InventoryNotFoundError()
            raise InsufficientStockError()

        self.session.add(
            StockMovement(
                product_id=product_id,
                kind=StockMovementKind.ADJUSTMENT,
                delta=delta,
                quantity_on_hand_after=on_hand_after,
                note=note,
                created_by=admin_id,
            )
        )
        self.session.commit()
        return self.get(product_id)

    def movements(self, product_id: UUID, limit: int, offset: int) -> list[StockMovement]:
        self.get(product_id)
        query = (
            select(StockMovement)
            .where(StockMovement.product_id == product_id)
            .order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(query))
