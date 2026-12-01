class CartFullError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"A cart can hold at most {limit} different products")
