class CategoryNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Category not found")


class SlugAlreadyExistsError(Exception):
    def __init__(self) -> None:
        super().__init__("A category with this slug already exists")


class CategoryInUseError(Exception):
    def __init__(self) -> None:
        super().__init__("Category still has products; move or remove them first")
