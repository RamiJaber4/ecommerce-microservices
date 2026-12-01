from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from shopping_cart_service.auth.dependencies import CurrentPrincipal
from shopping_cart_service.cart.exceptions import CartFullError
from shopping_cart_service.cart.schemas import CartResponse, SetQuantity
from shopping_cart_service.cart.service import CartService
from shopping_cart_service.cart.view import build_cart_view
from shopping_cart_service.catalog.client import (
    CatalogClient,
    CatalogUnavailableError,
    get_catalog_client,
)
from shopping_cart_service.database.session import get_db

# Always the caller's own cart: the user id comes from the token, never from the URL.
router = APIRouter(prefix="/cart", tags=["Cart"])

Db = Annotated[Session, Depends(get_db)]
Catalog = Annotated[CatalogClient, Depends(get_catalog_client)]


@router.get("", response_model=CartResponse)
def read_cart(principal: CurrentPrincipal, db: Db, catalog: Catalog) -> CartResponse:
    return build_cart_view(CartService(db).get(principal.user_id), catalog)


@router.put("/items/{product_id}", response_model=CartResponse)
def set_item_quantity(
    product_id: UUID,
    body: SetQuantity,
    principal: CurrentPrincipal,
    db: Db,
    catalog: Catalog,
) -> CartResponse:
    """Add the product, or change its quantity. Sends the desired quantity, not a change, so
    repeating the request is harmless."""
    try:
        for_sale = product_id in catalog.get_products([product_id])
    except CatalogUnavailableError as error:
        # Unlike reading, adding needs the catalog: it must not accept a product it cannot check.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The product catalog is temporarily unavailable",
        ) from error
    if not for_sale:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Product does not exist or is not for sale",
        )

    try:
        cart = CartService(db).set_item(principal.user_id, product_id, body.quantity)
    except CartFullError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return build_cart_view(cart, catalog)


@router.delete("/items/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_item(product_id: UUID, principal: CurrentPrincipal, db: Db) -> None:
    """Idempotent: removing a product that is not in the cart also returns 204."""
    CartService(db).remove_item(principal.user_id, product_id)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def clear_cart(principal: CurrentPrincipal, db: Db) -> None:
    CartService(db).clear(principal.user_id)
