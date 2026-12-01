"""One-time CLI to bootstrap the initial production Administrator account.

Usage:
  python -m app.cli.bootstrap_admin --name "SERN Admin" --email admin@org.example --credential-id ADMIN-HQ-01
  (reads BOOTSTRAP_ADMIN_PASSWORD from env or prompts securely via getpass)
"""

import argparse
import getpass
import os
import sys

from app.database.connection import SessionLocal
from app.services.admin_bootstrap_service import (
    AdminBootstrapConflictError,
    AdminBootstrapValidationError,
    bootstrap_initial_administrator,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="One-time SERN initial Administrator bootstrap")
    parser.add_argument("--name", default=os.environ.get("BOOTSTRAP_ADMIN_NAME", ""), help="Administrator display name")
    parser.add_argument("--email", default=os.environ.get("BOOTSTRAP_ADMIN_EMAIL", ""), help="Administrator email")
    parser.add_argument(
        "--credential-id",
        default=os.environ.get("BOOTSTRAP_ADMIN_ID", ""),
        help="Administrator credential ID (e.g. ADMIN-HQ-01)",
    )
    args = parser.parse_args(argv)

    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD")
    if not password:
        password = getpass.getpass("Initial Administrator password (min 12 chars): ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("ERROR: Passwords do not match.", file=sys.stderr)
            return 2

    with SessionLocal() as db:
        try:
            user = bootstrap_initial_administrator(
                db,
                name=args.name,
                email=args.email,
                credential_id=args.credential_id,
                password=password,
            )
            print(f"Created initial Administrator #{user.id} ({user.email}, credential_id={user.credential_id}).")
            return 0
        except (AdminBootstrapConflictError, AdminBootstrapValidationError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
