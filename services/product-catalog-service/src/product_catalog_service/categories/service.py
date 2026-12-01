from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from product_catalog_service.categories.exceptions import (
    CategoryInUseError,
    CategoryNotFoundError,
    SlugAlreadyExistsError,
)
from product_catalog_service.database.errors import violated_constraint
from product_catalog_service.database.models import Category


class CategoryService:
    def __init__(self, session: Session):
        self.session = session

    def list(self) -> list[Category]:
        return list(self.session.scalars(select(Category).order_by(Category.name, Category.id)))

    def get(self, category_id: UUID) -> Category:
        category = self.session.get(Category, category_id)
        if category is None:
            raise CategoryNotFoundError()
        return category

    def create(self, fields: dict[str, Any]) -> Category:
        category = Category(**fields)
        self.session.add(category)
        self._commit()
        return category

    def update(self, category_id: UUID, changes: dict[str, Any]) -> Category:
        category = self.get(category_id)
        for field, value in changes.items():
            setattr(category, field, value)
        self._commit()
        return category

    def delete(self, category_id: UUID) -> None:
        self.session.delete(self.get(category_id))
        self._commit()

    def _commit(self) -> None:
        # The database constraints are the real guards (they also hold under concurrent
        # requests), so map their violations instead of checking first.
        try:
            self.session.commit()
        except IntegrityError as error:
            self.session.rollback()
            constraint = violated_constraint(error)
            if constraint == "uq_categories_slug":
                raise SlugAlreadyExistsError() from error
            if constraint == "fk_products_category_id_categories":
                raise CategoryInUseError() from error
            raise
