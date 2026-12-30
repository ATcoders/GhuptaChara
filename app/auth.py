"""Named Basic-auth accounts with durable, bounded credential-attempt reservations."""
from dataclasses import dataclass
from hashlib import scrypt, sha256
from secrets import compare_digest, token_bytes
from threading import BoundedSemaphore
import base64
import re
import time

from fastapi import HTTPException, Request
from sqlalchemy import case, select, update
from app.db import SessionLocal
from app.models import Account, AuthThrottle

ROLES = ("admin", "analyst", "reviewer", "viewer")
WINDOW_SECONDS = 300
ATTEMPTS = 10
KDF_SLOTS = BoundedSemaphore(4)
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,63}")


@dataclass(frozen=True)
class Principal:
    id: int | None
    username: str
    role: str

    @property
    def actor(self):
        return f"{self.id}:{self.username}" if self.id is not None else self.username


def derive(password, salt):
    return scrypt(password.encode("utf-8"), salt=salt, n=32768, r=8, p=3, dklen=32, maxmem=64*1024*1024)


def password_hash(password):
    if not 16 <= len(password) <= 256 or len(password.encode("utf-8")) > 1024:
        raise ValueError("Password must contain 16–256 characters")
    salt = token_bytes(16)
    return "scrypt-v1$"+salt.hex()+"$"+derive(password, salt).hex()


def check_password(password, stored):
    try:
        version, salt, expected = stored.split("$")
        if version != "scrypt-v1" or len(salt) != 32 or len(expected) != 64:
            return False
        return compare_digest(derive(password, bytes.fromhex(salt)), bytes.fromhex(expected))
    except (ValueError, UnicodeError):
        return False


# Equal KDF work for an absent/disabled user, without an actual account secret.
DUMMY = "scrypt-v1$" + "00"*16 + "$" + "00"*32


def credentials(headers):
    if len(headers) != 1 or not headers[0].startswith("Basic ") or len(headers[0]) > 4096:
        return "", ""
    try:
        raw = base64.b64decode(headers[0][6:], validate=True).decode("utf-8")
        username, sep, password = raw.partition(":")
        if sep and USERNAME.fullmatch(username) and 0 < len(password) <= 256:
            return username, password
    except (ValueError, UnicodeError):
        pass
    return "", ""


def reserve(session, keys, window):
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    for key in sorted(keys):
        table = AuthThrottle.__table__
        statement = insert(table).values(key=key, window=window, attempts=1)
        # Affected-row counts are not portable for ORM/dialect upserts.
        # RETURNING yields exactly one key on insertion or a permitted update,
        # and no row if the conflict-update predicate refuses the attempt.
        result = session.execute(statement.on_conflict_do_update(index_elements=["key"],
            set_={"window": window, "attempts": case((table.c.window < window, 1), else_=table.c.attempts+1)},
            where=(table.c.window < window) | ((table.c.window == window) & (table.c.attempts < ATTEMPTS)))
            .returning(table.c.key)).scalar_one_or_none()
        if result != key:
            session.rollback()
            return False
    session.commit()
    return True


def refund(session, keys, window):
    for key in sorted(keys):
        session.execute(update(AuthThrottle).where(AuthThrottle.key == key, AuthThrottle.window == window,
                                                  AuthThrottle.attempts > 0).values(attempts=AuthThrottle.attempts-1))
    session.commit()


def authenticate(headers, peer):
    if not headers:
        return None, 401
    if not KDF_SLOTS.acquire(blocking=False):
        return None, 429
    try:
        username, password = credentials(headers)
        window = int(time.time()) // WINDOW_SECONDS
        with SessionLocal() as session:
            user = session.scalar(select(Account).where(Account.username == username)) if username else None
            keys = ["peer:"+sha256(peer.encode()).hexdigest()]
            if user:
                keys.append(f"account:{user.id}")
            # Each presented credential reserves a slot before expensive work.
            if not reserve(session, keys, window):
                return None, 429
            verified_hash = user.password_hash if user and user.enabled else DUMMY
            valid = check_password(password, verified_hash)
            if not valid or not user or not user.enabled or user.role not in ROLES:
                return None, 401
            # Re-read after hashing to reject concurrent disable or password rotation.
            session.expire_all()
            current = session.get(Account, user.id)
            if (not current or not current.enabled or current.role not in ROLES
                    or not compare_digest(current.password_hash, verified_hash)):
                return None, 401
            # Verify the hash identity against the originally authenticated credential.
            # user was expired above, so compare with the hash captured before verification.
            principal = Principal(current.id, current.username, current.role)
            refund(session, keys, window)
            return principal, 200
    finally:
        KDF_SLOTS.release()


def principal(request: Request):
    return request.state.principal


def require(request: Request, *roles):
    user = principal(request)
    if user.id is None or user.role not in roles:
        raise HTTPException(403, "Named account with the required role is necessary")
    return user
