class InvalidCredentialsError(Exception):
    def __init__(self) -> None:
        # One message for unknown email, wrong password and inactive account, so a response never
        # tells an attacker which of those it was.
        super().__init__("Incorrect email or password")
