from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from product_catalog_service.auth.internal import InternalCaller
from product_catalog_service.database.models import StockReservation
from product_catalog_service.database.session import get_db
from product_catalog_service.reservations.exceptions import (
    InsufficientStockError,
    InvalidReservationTransitionError,
    ProductUnavailableError,
    ReservationMismatchError,
    ReservationNotFoundError,
)
from product_catalog_service.reservations.schemas import ReservationCreate, ReservationResponse
from product_catalog_service.reservations.service import ReservationService

# Called by the Order Service, not by customers: reservations are addressed by order id.
router = APIRouter(prefix="/internal/reservations", tags=["Reservations (internal)"])

Db = Annotated[Session, Depends(get_db)]


def _not_found(error: ReservationNotFoundError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


def _conflict(error: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))


@router.post(
    "",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"description": "Replay: this order already has this reservation"},
        409: {"description": "Not enough stock, or the order has a different reservation"},
        422: {"description": "Invalid request, or a product that is unknown or inactive"},
    },
)
def reserve_stock(
    body: ReservationCreate,
    _: InternalCaller,
    db: Db,
    response: Response,
) -> StockReservation:
    items = {item.product_id: item.quantity for item in body.items}
    try:
        reservation, created = ReservationService(db).reserve(body.order_id, items)
    except InsufficientStockError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            # The product id tells the Order Service (and the customer) which line to fix.
            detail={"message": str(error), "product_id": str(error.product_id)},
        ) from error
    except ProductUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"message": str(error), "product_id": str(error.product_id)},
        ) from error
    except ReservationMismatchError as error:
        raise _conflict(error) from error

    if not created:
        response.status_code = status.HTTP_200_OK
    return reservation


@router.get("/{order_id}", response_model=ReservationResponse)
def read_reservation(order_id: UUID, _: InternalCaller, db: Db) -> StockReservation:
    try:
        return ReservationService(db).get(order_id)
    except ReservationNotFoundError as error:
        raise _not_found(error) from error


@router.post("/{order_id}/release", response_model=ReservationResponse)
def release_reservation(order_id: UUID, _: InternalCaller, db: Db) -> StockReservation:
    """The order was cancelled or failed: give the units back. Repeating it is harmless."""
    try:
        return ReservationService(db).release(order_id)
    except ReservationNotFoundError as error:
        raise _not_found(error) from error
    except InvalidReservationTransitionError as error:
        raise _conflict(error) from error


@router.post("/{order_id}/commit", response_model=ReservationResponse)
def commit_reservation(order_id: UUID, _: InternalCaller, db: Db) -> StockReservation:
    """The order was paid: the units leave stock for good. Repeating it is harmless."""
    try:
        return ReservationService(db).commit(order_id)
    except ReservationNotFoundError as error:
        raise _not_found(error) from error
    except InvalidReservationTransitionError as error:
        raise _conflict(error) from error
