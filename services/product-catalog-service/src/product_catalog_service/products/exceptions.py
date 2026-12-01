class ProductNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Product not found")


class SkuAlreadyExistsError(Exception):
    def __init__(self) -> None:
        super().__init__("A product with this SKU already exists")


class UnknownCategoryError(Exception):
    def __init__(self) -> None:
        super().__init__("Category does not exist")
