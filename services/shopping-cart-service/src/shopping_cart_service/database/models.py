from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, MetaData, Uuid, func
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

MAX_QUANTITY_PER_ITEM = 100


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    # One cart per user. A User Service id, so no foreign key across services.
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    items: Mapped[list["CartItem"]] = relationship(
        cascade="all, delete-orphan",
        lazy="selectin",
        # Oldest first, so the cart lists items in the order they were added.
        order_by="[CartItem.added_at, CartItem.product_id]",
    )


class CartItem(Base):
    """A product and how many of it. No price: the catalog owns prices, and the cart shows the
    current one each time it is read (ADR 001: prices are validated at checkout)."""

    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint(
            f"quantity BETWEEN 1 AND {MAX_QUANTITY_PER_ITEM}",
            name="quantity_in_range",
        ),
    )

    cart_id: Mapped[UUID] = mapped_column(
        ForeignKey("carts.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # A Product Catalog id, so no foreign key across services.
    product_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    quantity: Mapped[int]
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
