class IncorrectPasswordError(Exception):
    def __init__(self) -> None:
        super().__init__("Current password is incorrect")


class PasswordUnchangedError(Exception):
    def __init__(self) -> None:
        super().__init__("New password must be different from the current password")
