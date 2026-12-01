from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from product_catalog_service.auth.dependencies import AdminPrincipal
from product_catalog_service.categories.exceptions import (
    CategoryInUseError,
    CategoryNotFoundError,
    SlugAlreadyExistsError,
)
from product_catalog_service.categories.schemas import (
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
)
from product_catalog_service.categories.service import CategoryService
from product_catalog_service.database.models import Category
from product_catalog_service.database.session import get_db

router = APIRouter(prefix="/categories", tags=["Categories"])

Db = Annotated[Session, Depends(get_db)]


def _not_found(error: CategoryNotFoundError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


def _conflict(error: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))


@router.get("", response_model=list[CategoryResponse])
def list_categories(db: Db) -> list[Category]:
    return CategoryService(db).list()


@router.get("/{category_id}", response_model=CategoryResponse)
def read_category(category_id: UUID, db: Db) -> Category:
    try:
        return CategoryService(db).get(category_id)
    except CategoryNotFoundError as error:
        raise _not_found(error) from error


@router.post("", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(body: CategoryCreate, _: AdminPrincipal, db: Db) -> Category:
    try:
        return CategoryService(db).create(body.model_dump())
    except SlugAlreadyExistsError as error:
        raise _conflict(error) from error


@router.patch("/{category_id}", response_model=CategoryResponse)
def update_category(
    category_id: UUID,
    body: CategoryUpdate,
    _: AdminPrincipal,
    db: Db,
) -> Category:
    try:
        return CategoryService(db).update(category_id, body.model_dump(exclude_unset=True))
    except CategoryNotFoundError as error:
        raise _not_found(error) from error
    except SlugAlreadyExistsError as error:
        raise _conflict(error) from error


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: UUID, _: AdminPrincipal, db: Db) -> None:
    try:
        CategoryService(db).delete(category_id)
    except CategoryNotFoundError as error:
        raise _not_found(error) from error
    except CategoryInUseError as error:
        raise _conflict(error) from error
