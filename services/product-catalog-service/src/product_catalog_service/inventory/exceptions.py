class InventoryNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Product not found")


class InsufficientStockError(Exception):
    def __init__(self) -> None:
        super().__init__("Stock cannot drop below zero or below the quantity reserved for orders")
