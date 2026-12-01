"""Operator and scheduled commands.

    python -m product_catalog_service.cli release-expired-reservations [--every SECONDS]

Run it on a schedule (a cron job, a Kubernetes CronJob, or with --every as a long-running
process, which is how docker-compose runs it) so that orders that never finish do not hold
stock forever.
"""

import argparse
import sys
import time
import traceback

from product_catalog_service.database.session import get_session_factory
from product_catalog_service.reservations.service import ReservationService


def release_expired_reservations() -> int:
    with get_session_factory()() as session:
        return ReservationService(session).release_expired()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m product_catalog_service.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    expire = commands.add_parser(
        "release-expired-reservations",
        help="Release reservations whose hold has expired",
    )
    expire.add_argument(
        "--every",
        type=int,
        metavar="SECONDS",
        help="Keep running and sweep every SECONDS instead of once",
    )

    args = parser.parse_args(argv)

    if args.command == "release-expired-reservations":
        if args.every is None:
            # A single run lets errors propagate, so a scheduler sees the failed exit code.
            print(f"Released {release_expired_reservations()} expired reservation(s)")
            return 0

        while True:
            try:
                released = release_expired_reservations()
                print(f"Released {released} expired reservation(s)", flush=True)
            except Exception:
                # A long-running sweeper must outlive a database blip (or starting before the
                # migrations ran): log it and try again on the next round.
                traceback.print_exc()
            time.sleep(args.every)
    return 0


if __name__ == "__main__":
    sys.exit(main())
