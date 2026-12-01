from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from product_catalog_service.database.errors import violated_constraint
from product_catalog_service.database.models import InventoryItem, Product
from product_catalog_service.products.exceptions import (
    ProductNotFoundError,
    SkuAlreadyExistsError,
    UnknownCategoryError,
)


@dataclass(frozen=True)
class ProductFilter:
    category_id: UUID | None = None
    search: str | None = None
    include_inactive: bool = False
    # Fetch specific products in one call (e.g. everything in a cart) instead of one by one.
    ids: frozenset[UUID] | None = None


def _escape_like(text: str) -> str:
    # Otherwise a search for "50%" or "a_b" would treat % and _ as wildcards.
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ProductService:
    def __init__(self, session: Session):
        self.session = session

    def list(self, filters: ProductFilter, limit: int, offset: int) -> tuple[list[Product], int]:
        query = self._filtered(select(Product), filters)
        total = self.session.scalar(self._filtered(select(func.count(Product.id)), filters))
        # Newest first; id breaks ties so pages never overlap or skip rows.
        items = self.session.scalars(
            query.order_by(Product.created_at.desc(), Product.id.desc()).limit(limit).offset(offset)
        )
        return list(items), total

    def get(self, product_id: UUID, include_inactive: bool = False) -> Product:
        product = self.session.get(Product, product_id)
        # An inactive product is hidden from customers as if it did not exist.
        if product is None or (not product.is_active and not include_inactive):
            raise ProductNotFoundError()
        return product

    def create(self, fields: dict[str, Any]) -> Product:
        product = Product(**fields)
        # Same transaction as the product, so a product never exists without its stock row.
        self.session.add_all([product, InventoryItem(product=product)])
        self._commit()
        return product

    def update(self, product_id: UUID, changes: dict[str, Any]) -> Product:
        product = self.get(product_id, include_inactive=True)
        for field, value in changes.items():
            setattr(product, field, value)
        self._commit()
        return product

    @staticmethod
    def _filtered(query: Select, filters: ProductFilter) -> Select:
        if not filters.include_inactive:
            query = query.where(Product.is_active)
        if filters.category_id is not None:
            query = query.where(Product.category_id == filters.category_id)
        if filters.ids is not None:
            query = query.where(Product.id.in_(filters.ids))
        if filters.search:
            query = query.where(
                Product.name.ilike(f"%{_escape_like(filters.search)}%", escape="\\")
            )
        return query

    def _commit(self) -> None:
        # The constraints are the real guards (they also hold under concurrent requests), so map
        # their violations instead of checking first.
        try:
            self.session.commit()
        except IntegrityError as error:
            self.session.rollback()
            constraint = violated_constraint(error)
            if constraint == "uq_products_sku":
                raise SkuAlreadyExistsError() from error
            if constraint == "fk_products_category_id_categories":
                raise UnknownCategoryError() from error
            raise
