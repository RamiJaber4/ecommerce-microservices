from decimal import Decimal

from shopping_cart_service.cart.schemas import CartLine, CartProduct, CartResponse
from shopping_cart_service.catalog.client import (
    CatalogClient,
    CatalogProduct,
    CatalogUnavailableError,
)
from shopping_cart_service.database.models import Cart

EMPTY_CART = CartResponse(
    items=[], total_quantity=0, subtotal=Decimal("0.00"), pricing_complete=True
)


def build_cart_view(cart: Cart | None, catalog: CatalogClient) -> CartResponse:
    """The stored lines, priced with the catalog's current data.

    Degrades instead of failing: if the catalog is down the cart is still returned, with its
    lines but without prices, so a catalog outage does not take the cart down with it.
    """
    if cart is None or not cart.items:
        return EMPTY_CART

    products: dict | None
    try:
        products = catalog.get_products([item.product_id for item in cart.items])
    except CatalogUnavailableError:
        products = None

    lines = [_line(item, products) for item in cart.items]
    return CartResponse(
        items=lines,
        total_quantity=sum(line.quantity for line in lines),
        subtotal=sum(
            (line.line_total for line in lines if line.line_total is not None), Decimal("0.00")
        ),
        pricing_complete=all(line.available for line in lines),
    )


def _line(item, products: dict | None) -> CartLine:
    if products is None:
        return CartLine(
            product_id=item.product_id,
            quantity=item.quantity,
            added_at=item.added_at,
            available=None,
            product=None,
            line_total=None,
        )

    product: CatalogProduct | None = products.get(item.product_id)
    return CartLine(
        product_id=item.product_id,
        quantity=item.quantity,
        added_at=item.added_at,
        available=product is not None,
        product=(
            CartProduct(
                sku=product.sku,
                name=product.name,
                price=product.price,
                image_url=product.image_url,
            )
            if product
            else None
        ),
        line_total=product.price * item.quantity if product else None,
    )
