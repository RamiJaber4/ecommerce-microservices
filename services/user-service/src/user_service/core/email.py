def normalize_email(email: str) -> str:
    # Registration and login must normalize identically, or a user could register an address
    # they can never log in with.
    return email.strip().lower()
