from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from product_catalog_service.auth.dependencies import AdminPrincipal, OptionalPrincipal, is_admin
from product_catalog_service.database.models import Product
from product_catalog_service.database.session import get_db
from product_catalog_service.products.exceptions import (
    ProductNotFoundError,
    SkuAlreadyExistsError,
    UnknownCategoryError,
)
from product_catalog_service.products.schemas import (
    ProductCreate,
    ProductPage,
    ProductResponse,
    ProductUpdate,
)
from product_catalog_service.products.service import ProductFilter, ProductService

router = APIRouter(prefix="/products", tags=["Products"])

# Matches the largest page, so one request can always return every requested product.
MAX_IDS = 100

Db = Annotated[Session, Depends(get_db)]


def _error(status_code: int, error: Exception) -> HTTPException:
    return HTTPException(status_code=status_code, detail=str(error))


@router.get("", response_model=ProductPage)
def list_products(
    db: Db,
    principal: OptionalPrincipal,
    category_id: UUID | None = None,
    ids: Annotated[
        list[UUID] | None,
        Query(
            max_length=MAX_IDS,
            description="Only these products (repeat the parameter). Missing or inactive ones "
            "are simply not returned.",
        ),
    ] = None,
    q: Annotated[str | None, Query(max_length=100, description="Search in product names")] = None,
    include_inactive: Annotated[bool, Query(description="Admins only")] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProductPage:
    if include_inactive and not is_admin(principal):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can list inactive products",
        )

    filters = ProductFilter(
        category_id=category_id,
        search=q.strip() if q else None,
        ids=frozenset(ids) if ids else None,
        include_inactive=include_inactive,
    )
    items, total = ProductService(db).list(filters, limit=limit, offset=offset)
    return ProductPage(
        items=[ProductResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{product_id}", response_model=ProductResponse)
def read_product(product_id: UUID, db: Db, principal: OptionalPrincipal) -> Product:
    try:
        return ProductService(db).get(product_id, include_inactive=is_admin(principal))
    except ProductNotFoundError as error:
        raise _error(status.HTTP_404_NOT_FOUND, error) from error


@router.post("", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(body: ProductCreate, _: AdminPrincipal, db: Db) -> Product:
    try:
        return ProductService(db).create(body.model_dump())
    except SkuAlreadyExistsError as error:
        raise _error(status.HTTP_409_CONFLICT, error) from error
    except UnknownCategoryError as error:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, error) from error


@router.patch("/{product_id}", response_model=ProductResponse)
def update_product(product_id: UUID, body: ProductUpdate, _: AdminPrincipal, db: Db) -> Product:
    try:
        return ProductService(db).update(product_id, body.model_dump(exclude_unset=True))
    except ProductNotFoundError as error:
        raise _error(status.HTTP_404_NOT_FOUND, error) from error
    except UnknownCategoryError as error:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, error) from error
