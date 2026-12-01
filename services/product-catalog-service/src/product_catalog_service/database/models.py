from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    MetaData,
    Numeric,
    String,
    Text,
    Uuid,
    func,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from uuid6 import uuid7

# Explicit naming keeps constraint/index names deterministic, so Alembic can drop or alter them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class Category(TimestampMixin, Base):
    __tablename__ = "categories"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(100))
    # The stable, URL-friendly identifier (e.g. "laptops"); names may change, slugs should not.
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("price >= 0", name="price_not_negative"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    # Stock keeping unit: the merchant's own product code, unique and never reused.
    sku: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    # NUMERIC, never float: money must add up exactly. Single currency for the MVP.
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # A URL only: image bytes belong in object storage behind a CDN, not in this database.
    image_url: Mapped[str | None] = mapped_column(String(2048))
    # RESTRICT: a category that still has products cannot be deleted out from under them.
    category_id: Mapped[UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"),
        index=True,
    )
    # Products are deactivated, never deleted, because orders keep referring to them.
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())


class InventoryItem(Base):
    """Stock for one product. Every product has exactly one row, created with the product."""

    __tablename__ = "inventory_items"
    # The database enforces the invariants, so no code path (or concurrent race) can break them.
    __table_args__ = (
        CheckConstraint("quantity_on_hand >= 0", name="on_hand_not_negative"),
        CheckConstraint("quantity_reserved >= 0", name="reserved_not_negative"),
        CheckConstraint("quantity_reserved <= quantity_on_hand", name="reserved_within_on_hand"),
    )

    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    # Lets the unit of work insert the product before its stock row in the same flush.
    product: Mapped[Product] = relationship()
    # Physically in stock, including units held for orders that are not paid yet.
    quantity_on_hand: Mapped[int] = mapped_column(default=0, server_default="0")
    # Held by open reservations; available to sell = on hand - reserved.
    quantity_reserved: Mapped[int] = mapped_column(default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class StockMovementKind(StrEnum):
    ADJUSTMENT = "adjustment"
    # Units leaving the warehouse for a paid order (a committed reservation).
    SALE = "sale"


class StockMovement(Base):
    """Append-only history of every change to quantity_on_hand: who changed it, by how much, why."""

    __tablename__ = "stock_movements"
    __table_args__ = (CheckConstraint("delta <> 0", name="delta_not_zero"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        index=True,
    )
    kind: Mapped[StockMovementKind] = mapped_column(
        # VARCHAR rather than a native ENUM, so adding a kind is a plain migration.
        Enum(
            StockMovementKind,
            native_enum=False,
            length=20,
            values_callable=lambda kinds: [kind.value for kind in kinds],
        ),
    )
    delta: Mapped[int]
    quantity_on_hand_after: Mapped[int]
    note: Mapped[str | None] = mapped_column(String(500))
    # The admin who made the change (a User Service id, so no foreign key across services).
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class ReservationStatus(StrEnum):
    # Stock is held for the order (quantity_reserved), but has not left the warehouse.
    RESERVED = "reserved"
    # The order was cancelled or failed, or the hold expired: the units are available again.
    RELEASED = "released"
    # The order was paid: the units left quantity_on_hand for good.
    COMMITTED = "committed"


def _enum_column(enum: type[StrEnum]) -> Enum:
    # VARCHAR rather than a native ENUM, so adding a value is a plain migration.
    return Enum(
        enum,
        native_enum=False,
        length=20,
        values_callable=lambda members: [member.value for member in members],
    )


class StockReservation(TimestampMixin, Base):
    """Stock held for one order, created and settled by the Order Service."""

    __tablename__ = "stock_reservations"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    # Unique: one reservation per order. This is what makes "reserve" idempotent - a retried
    # request finds the reservation it already made instead of holding the stock twice.
    order_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), unique=True)
    status: Mapped[ReservationStatus] = mapped_column(_enum_column(ReservationStatus))
    # After this, a still-open reservation is released so abandoned orders cannot hold stock.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    items: Mapped[list["StockReservationItem"]] = relationship(
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="StockReservationItem.product_id",
    )


class StockReservationItem(Base):
    __tablename__ = "stock_reservation_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    reservation_id: Mapped[UUID] = mapped_column(
        ForeignKey("stock_reservations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    quantity: Mapped[int]
