"""Operator commands that have no HTTP endpoint on purpose.

    python -m user_service.cli set-role <email> <customer|admin>

There is no API for granting the admin role: an endpoint for that would itself need an admin, and
the first admin has to come from somewhere. Running this needs database access, which is the
right bar for it.
"""

import argparse
import sys

from user_service.core.email import normalize_email
from user_service.database.models import UserRole
from user_service.database.session import get_session_factory
from user_service.users.registration.repository import UserRepository


def set_role(email: str, role: UserRole) -> bool:
    """Return False when no user has that email."""
    with get_session_factory()() as session:
        user = UserRepository(session).get_by_email(normalize_email(email))
        if user is None:
            return False

        if user.role != role:
            user.role = role
            # Tokens carry the role, so revoke the ones that still state the old one; the user
            # logs in again to get a token with the new role.
            user.token_version += 1
            session.commit()
        return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m user_service.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    set_role_parser = commands.add_parser("set-role", help="Change a user's role")
    set_role_parser.add_argument("email")
    set_role_parser.add_argument("role", choices=[role.value for role in UserRole])

    args = parser.parse_args(argv)

    if args.command == "set-role":
        if not set_role(args.email, UserRole(args.role)):
            print(f"No user with email {args.email!r}", file=sys.stderr)
            return 1
        print(f"{normalize_email(args.email)} is now {args.role}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
