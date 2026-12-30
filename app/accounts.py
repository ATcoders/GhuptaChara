"""Trusted local operator account management. Passwords are prompted, never arguments."""
import argparse
from getpass import getpass
import time

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from app.auth import ROLES, USERNAME, WINDOW_SECONDS, password_hash
from app.db import SessionLocal
from app.models import Account, AuthThrottle


def new_password():
    password = getpass("Password (16+ characters): ")
    if password != getpass("Repeat password: "):
        raise ValueError("Passwords do not match")
    return password_hash(password)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add")
    add.add_argument("username")
    add.add_argument("--role", choices=ROLES, required=True)
    role = sub.add_parser("role")
    role.add_argument("username")
    role.add_argument("role", choices=ROLES)
    for cmd in ("enable", "disable", "password"):
        sub.add_parser(cmd).add_argument("username")
    sub.add_parser("list")
    sub.add_parser("prune-throttles")
    args = p.parse_args(argv)
    try:
        with SessionLocal() as session:
            session.info["actor"] = "trusted-account-cli"
            if args.command == "list":
                for row in session.scalars(select(Account).order_by(Account.id)):
                    print(row.id, row.username, row.role, "enabled" if row.enabled else "disabled")
                return 0
            if args.command == "prune-throttles":
                result = session.execute(delete(AuthThrottle).where(AuthThrottle.window < int(time.time())//WINDOW_SECONDS))
                session.commit()
                print(f"Removed {result.rowcount} expired throttle records")
                return 0
            if not USERNAME.fullmatch(args.username):
                raise ValueError("Use a 3–64 character lowercase account name")
            row = session.scalar(select(Account).where(Account.username == args.username))
            if args.command == "add":
                if row is not None:
                    raise ValueError("Username already exists")
                session.add(Account(username=args.username, role=args.role, password_hash=new_password()))
            else:
                if row is None:
                    raise ValueError("Account not found")
                if args.command in {"enable", "disable"}:
                    row.enabled = args.command == "enable"
                elif args.command == "role":
                    row.role = args.role
                else:
                    row.password_hash = new_password()
            session.commit()
            print("Account operation completed")
            return 0
    except (ValueError, IntegrityError) as exc:
        p.error("Account operation rejected" if isinstance(exc, IntegrityError) else str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
