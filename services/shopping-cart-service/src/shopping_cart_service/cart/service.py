from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from uuid6 import uuid7

from shopping_cart_service.cart.exceptions import CartFullError
from shopping_cart_service.database.models import Cart, CartItem

MAX_DISTINCT_ITEMS = 50


class CartService:
    """The user's cart. Every write is idempotent: it states the result, not a change."""

    def __init__(self, session: Session):
        self.session = session

    def get(self, user_id: UUID) -> Cart | None:
        return self.session.scalar(select(Cart).where(Cart.user_id == user_id))

    def set_item(self, user_id: UUID, product_id: UUID, quantity: int) -> Cart:
        """Make the cart hold exactly `quantity` of the product, adding the line if needed.

        Setting a quantity rather than adding to it means a retried request (after a timeout,
        a double click) changes nothing the second time.
        """
        cart_id = self._lock_cart(user_id)

        is_new_line = (
            self.session.scalar(
                select(CartItem.product_id).where(
                    CartItem.cart_id == cart_id,
                    CartItem.product_id == product_id,
                )
            )
            is None
        )
        if is_new_line:
            # Counted under the cart lock, so two concurrent adds cannot both squeeze past it.
            lines = self.session.scalar(
                select(func.count()).select_from(CartItem).where(CartItem.cart_id == cart_id)
            )
            if lines >= MAX_DISTINCT_ITEMS:
                self.session.rollback()
                raise CartFullError(MAX_DISTINCT_ITEMS)

        self.session.execute(
            insert(CartItem)
            .values(cart_id=cart_id, product_id=product_id, quantity=quantity)
            .on_conflict_do_update(
                index_elements=[CartItem.cart_id, CartItem.product_id],
                set_={"quantity": quantity},
            )
        )
        self._touch(cart_id)
        self.session.commit()
        return self._reload(user_id)

    def remove_item(self, user_id: UUID, product_id: UUID) -> None:
        """Idempotent: removing a product that is not in the cart is not an error."""
        cart = self.get(user_id)
        if cart is None:
            return
        result = self.session.execute(
            delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id)
        )
        if result.rowcount:
            self._touch(cart.id)
        self.session.commit()

    def clear(self, user_id: UUID) -> None:
        cart = self.get(user_id)
        if cart is None:
            return
        self.session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        self._touch(cart.id)
        self.session.commit()

    def _lock_cart(self, user_id: UUID) -> UUID:
        # Create the cart on first use. ON CONFLICT DO NOTHING makes a concurrent first request
        # wait and then use the same cart instead of failing on the unique user_id.
        self.session.execute(
            insert(Cart)
            .values(id=uuid7(), user_id=user_id)
            .on_conflict_do_nothing(index_elements=[Cart.user_id])
        )
        # Serializes writes to one user's cart (and only that cart).
        return self.session.scalar(select(Cart.id).where(Cart.user_id == user_id).with_for_update())

    def _touch(self, cart_id: UUID) -> None:
        self.session.execute(update(Cart).where(Cart.id == cart_id).values(updated_at=func.now()))

    def _reload(self, user_id: UUID) -> Cart:
        self.session.expire_all()
        return self.get(user_id)
