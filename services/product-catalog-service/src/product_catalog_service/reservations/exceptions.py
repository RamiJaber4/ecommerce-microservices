from uuid import UUID

from product_catalog_service.database.models import ReservationStatus


class ReservationNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("No reservation for this order")


class InsufficientStockError(Exception):
    def __init__(self, product_id: UUID) -> None:
        super().__init__("Not enough stock available")
        self.product_id = product_id


class ProductUnavailableError(Exception):
    def __init__(self, product_id: UUID) -> None:
        super().__init__("Product does not exist or is not for sale")
        self.product_id = product_id


class ReservationMismatchError(Exception):
    def __init__(self) -> None:
        super().__init__("This order already has a reservation with different items")


class InvalidReservationTransitionError(Exception):
    def __init__(self, current: ReservationStatus, action: str) -> None:
        super().__init__(f"Cannot {action} a reservation that is {current.value}")
        self.current = current
