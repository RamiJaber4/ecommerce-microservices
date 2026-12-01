from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from product_catalog_service.auth.dependencies import AdminPrincipal
from product_catalog_service.database.models import InventoryItem, StockMovement
from product_catalog_service.database.session import get_db
from product_catalog_service.inventory.exceptions import (
    InsufficientStockError,
    InventoryNotFoundError,
)
from product_catalog_service.inventory.schemas import (
    InventoryResponse,
    StockAdjustment,
    StockMovementResponse,
)
from product_catalog_service.inventory.service import InventoryService

# Admin only: stock levels are operational data, not shown to customers.
router = APIRouter(prefix="/products/{product_id}/inventory", tags=["Inventory"])

Db = Annotated[Session, Depends(get_db)]


def _not_found(error: InventoryNotFoundError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.get("", response_model=InventoryResponse)
def read_inventory(product_id: UUID, _: AdminPrincipal, db: Db) -> InventoryItem:
    try:
        return InventoryService(db).get(product_id)
    except InventoryNotFoundError as error:
        raise _not_found(error) from error


@router.post("/adjustments", response_model=InventoryResponse)
def adjust_stock(
    product_id: UUID,
    body: StockAdjustment,
    admin: AdminPrincipal,
    db: Db,
) -> InventoryItem:
    try:
        return InventoryService(db).adjust(
            product_id,
            delta=body.delta,
            note=body.note,
            admin_id=admin.user_id,
        )
    except InventoryNotFoundError as error:
        raise _not_found(error) from error
    except InsufficientStockError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/movements", response_model=list[StockMovementResponse])
def list_movements(
    product_id: UUID,
    _: AdminPrincipal,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[StockMovement]:
    try:
        return InventoryService(db).movements(product_id, limit=limit, offset=offset)
    except InventoryNotFoundError as error:
        raise _not_found(error) from error
