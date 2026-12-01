from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from uuid6 import uuid7

from product_catalog_service.core.config import get_settings
from product_catalog_service.database.models import (
    InventoryItem,
    Product,
    ReservationStatus,
    StockMovement,
    StockMovementKind,
    StockReservation,
    StockReservationItem,
)
from product_catalog_service.reservations.exceptions import (
    InsufficientStockError,
    InvalidReservationTransitionError,
    ProductUnavailableError,
    ReservationMismatchError,
    ReservationNotFoundError,
)

# How many expired reservations one sweep transaction releases at most.
EXPIRY_BATCH_SIZE = 100


class ReservationService:
    """Holds stock for orders: reserve, then either commit (paid) or release (cancelled).

    Every operation is idempotent, so the Order Service can safely retry after a timeout or
    redelivered message without holding or deducting stock twice.
    """

    def __init__(self, session: Session):
        self.session = session

    # --- reserve ------------------------------------------------------------------------------

    def reserve(
        self,
        order_id: UUID,
        items: dict[UUID, int],
    ) -> tuple[StockReservation, bool]:
        """Hold stock for every item, or for none. Returns (reservation, newly_created)."""
        ttl = timedelta(minutes=get_settings().reservation_ttl_minutes)

        # Claim the order id first. ON CONFLICT DO NOTHING makes a concurrent duplicate wait
        # for this transaction and then see the row instead of inserting a second one.
        reservation_id = self.session.scalar(
            insert(StockReservation)
            .values(
                id=uuid7(),
                order_id=order_id,
                status=ReservationStatus.RESERVED,
                expires_at=datetime.now(UTC) + ttl,
            )
            .on_conflict_do_nothing(index_elements=[StockReservation.order_id])
            .returning(StockReservation.id)
        )

        if reservation_id is None:
            # A retry of a request that already succeeded: answer with what it created.
            self.session.rollback()
            existing = self._get(order_id)
            if {item.product_id: item.quantity for item in existing.items} != items:
                raise ReservationMismatchError()
            return existing, False

        # Always lock inventory rows in the same (product id) order, so two orders sharing
        # products cannot each hold one row and wait for the other's (a deadlock).
        for product_id in sorted(items):
            self._hold(product_id, items[product_id])

        self.session.add_all(
            StockReservationItem(reservation_id=reservation_id, product_id=pid, quantity=qty)
            for pid, qty in items.items()
        )
        self.session.commit()
        return self._get(order_id), True

    def _hold(self, product_id: UUID, quantity: int) -> None:
        # Check and increment in one statement: PostgreSQL row-locks the inventory row, so
        # concurrent reservations queue up on it and each sees the stock the previous one left.
        held = self.session.scalar(
            update(InventoryItem)
            .where(
                InventoryItem.product_id == product_id,
                InventoryItem.quantity_on_hand - InventoryItem.quantity_reserved >= quantity,
                InventoryItem.product_id == Product.id,
                Product.is_active,
            )
            .values(quantity_reserved=InventoryItem.quantity_reserved + quantity)
            .returning(InventoryItem.product_id)
        )
        if held is None:
            # Undo the holds already made for earlier items and the reservation row: all or
            # nothing.
            self.session.rollback()
            product = self.session.get(Product, product_id)
            if product is None or not product.is_active:
                raise ProductUnavailableError(product_id)
            raise InsufficientStockError(product_id)

    # --- read -----------------------------------------------------------------------------------

    def get(self, order_id: UUID) -> StockReservation:
        return self._get(order_id)

    def _get(self, order_id: UUID, lock: bool = False) -> StockReservation:
        query = select(StockReservation).where(StockReservation.order_id == order_id)
        if lock:
            # Serializes release / commit / expiry of the same reservation.
            query = query.with_for_update()
        reservation = self.session.scalar(query)
        if reservation is None:
            raise ReservationNotFoundError()
        return reservation

    # --- release / commit -------------------------------------------------------------------

    def release(self, order_id: UUID) -> StockReservation:
        reservation = self._get(order_id, lock=True)
        if reservation.status is ReservationStatus.RELEASED:
            self.session.rollback()
            return self._get(order_id)  # already done: a retry
        if reservation.status is ReservationStatus.COMMITTED:
            self.session.rollback()
            raise InvalidReservationTransitionError(reservation.status, "release")

        self._release_locked(reservation)
        self.session.commit()
        return self._get(order_id)

    def commit(self, order_id: UUID) -> StockReservation:
        reservation = self._get(order_id, lock=True)
        if reservation.status is ReservationStatus.COMMITTED:
            self.session.rollback()
            return self._get(order_id)  # already done: a retry
        if reservation.status is ReservationStatus.RELEASED:
            # Includes a hold that expired before payment finished. The units may have been
            # sold to someone else since, so the Order Service must compensate (refund).
            self.session.rollback()
            raise InvalidReservationTransitionError(reservation.status, "commit")

        for item in reservation.items:  # ordered by product_id, like reserve
            on_hand_after = self.session.scalar(
                update(InventoryItem)
                .where(InventoryItem.product_id == item.product_id)
                .values(
                    quantity_on_hand=InventoryItem.quantity_on_hand - item.quantity,
                    quantity_reserved=InventoryItem.quantity_reserved - item.quantity,
                )
                .returning(InventoryItem.quantity_on_hand)
            )
            self.session.add(
                StockMovement(
                    product_id=item.product_id,
                    kind=StockMovementKind.SALE,
                    delta=-item.quantity,
                    quantity_on_hand_after=on_hand_after,
                    note=f"order {order_id}",
                )
            )
        reservation.status = ReservationStatus.COMMITTED
        self.session.commit()
        return self._get(order_id)

    def _release_locked(self, reservation: StockReservation) -> None:
        for item in reservation.items:  # ordered by product_id, like reserve
            self.session.execute(
                update(InventoryItem)
                .where(InventoryItem.product_id == item.product_id)
                .values(quantity_reserved=InventoryItem.quantity_reserved - item.quantity)
            )
        reservation.status = ReservationStatus.RELEASED

    # --- expiry ---------------------------------------------------------------------------------

    def release_expired(self, now: datetime | None = None) -> int:
        """Release reservations whose hold ran out. Returns how many were released."""
        now = now or datetime.now(UTC)
        released = 0
        while True:
            batch = list(
                self.session.scalars(
                    select(StockReservation)
                    .where(
                        StockReservation.status == ReservationStatus.RESERVED,
                        StockReservation.expires_at < now,
                    )
                    .order_by(StockReservation.expires_at)
                    .limit(EXPIRY_BATCH_SIZE)
                    # Skip reservations another transaction is committing or releasing right
                    # now; they are settled by that transaction, and the next sweep re-checks.
                    .with_for_update(skip_locked=True)
                )
            )
            if not batch:
                self.session.rollback()
                return released

            for reservation in batch:
                self._release_locked(reservation)
            self.session.commit()
            released += len(batch)
