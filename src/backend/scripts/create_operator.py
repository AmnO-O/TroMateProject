"""CLI utility to bootstrap an App Operator Console account with TOTP 2FA (UC14).

Usage (from src/backend):
    uv run python scripts/create_operator.py --username admin --password "..."
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from app.db.session import dispose_engine
from app.db.unit_of_work import UnitOfWork
from app.services.errors import ServiceError
from app.services.operator_service import OperatorService


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create a TroMate operator account and print its TOTP 2FA setup details."
    )
    parser.add_argument("--username", required=True, help="Operator login username (1-64 chars)")
    parser.add_argument(
        "--password",
        default=None,
        help="Operator password (prompted securely if omitted)",
    )
    return parser


async def _run(username: str, password: str) -> int:
    service = OperatorService(uow_factory=UnitOfWork, jwt_secret="cli-bootstrap")
    try:
        account_id, totp_secret, otpauth_uri = await service.create_operator(username, password)
    except ServiceError as exc:
        print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1
    finally:
        await dispose_engine()

    print("Operator account created:")
    print(f"  ID:          {account_id}")
    print(f"  Username:    {username.strip()}")
    print(f"  TOTP Secret: {totp_secret}")
    print(f"  otpauth URI: {otpauth_uri}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    password = args.password
    if password is None:
        password = getpass.getpass("Operator password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Error: passwords do not match.", file=sys.stderr)
            return 1
    return asyncio.run(_run(args.username, password))


if __name__ == "__main__":
    raise SystemExit(main())
