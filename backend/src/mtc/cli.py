"""Server-side commands. Run from backend/ with the app's environment.

    python -m mtc.cli create-admin

Creates the first admin, once. There is no web route for this.
"""

import argparse
import asyncio
import getpass
import sys

from mtc.auth import accounts
from mtc.auth.totp import build_provisioning_uri, generate_totp_secret
from mtc.db.main import close_pool, get_pool


async def create_admin(name: str | None, email: str | None, phone: str | None) -> int:
    pool = await get_pool()
    try:
        async with pool.acquire() as conn:
            if await accounts.admin_exists(conn):
                print("An admin already exists. Ask them to invite you.", file=sys.stderr)
                return 1

        name = name or input("Full name: ").strip()
        if not email and not phone:
            email = input("Email: ").strip()
        password = getpass.getpass("Password (12+ characters, mixed case, a number): ")
        if password != getpass.getpass("Password again: "):
            print("The passwords do not match.", file=sys.stderr)
            return 1

        secret = generate_totp_secret()
        uri = build_provisioning_uri(secret=secret, staff_id=email or phone or name)
        print("\nAdd this to your authenticator app. It is shown only once.")
        print(f"  Setup key: {secret}")
        print(f"  Or link:   {uri}\n")
        code = input("6-digit code from the app: ").strip()

        async with pool.acquire() as conn:
            _, recovery_codes = await accounts.create_first_admin(
                conn,
                display_name=name,
                email=email,
                phone=phone,
                password=password,
                totp_secret=secret,
                totp_code=code,
            )
    except accounts.AccountError as exc:
        print(f"Not created: {exc.reason}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled. Nothing was created.", file=sys.stderr)
        return 1
    finally:
        await close_pool()
    print("\nAdmin created. Keep these recovery codes somewhere safe, away from your phone.")
    print("Each one works once in place of an authenticator code. They are shown only once.\n")
    for recovery_code in recovery_codes:
        print(f"  {recovery_code}")
    print("\nSign in to the console with the next code your app shows, then invite a second admin.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mtc.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="create the first admin, once")
    admin.add_argument("--name")
    admin.add_argument("--email")
    admin.add_argument("--phone")
    args = parser.parse_args(argv)
    # The password is always prompted for, so it never lands in shell history.
    return asyncio.run(create_admin(args.name, args.email, args.phone))


if __name__ == "__main__":
    sys.exit(main())
