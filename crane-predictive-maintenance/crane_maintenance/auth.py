"""Admin login. Passwords are stored only as bcrypt hashes."""

import os
import secrets
import time

import bcrypt

from . import database
from .config import logger

ADMIN = "admin"
ROLES = ("viewer", ADMIN)
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_BYTES = 72  # bcrypt ignores or rejects anything longer

MAX_FAILURES = 5
LOCK_SECONDS = 60
_failures: dict[str, tuple[int, float]] = {}  # username -> number of failures, time of the last one

# Checked when the username is unknown, so both cases take about as long.
_DUMMY_HASH = bcrypt.hashpw(secrets.token_bytes(16), bcrypt.gensalt())


def _hash(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def is_locked(username: str) -> bool:
    count, last = _failures.get(username, (0, 0.0))
    if count and time.monotonic() - last >= LOCK_SECONDS:
        del _failures[username]
        return False
    return count >= MAX_FAILURES


def verify_admin(username: str, password: str) -> bool:
    """True only for a correct password on an admin account that is not locked."""
    if is_locked(username):
        logger.warning("Login refused: too many recent failures")
        return False
    user = database.get_user(username)
    stored = user["hashed_password"].encode() if user else _DUMMY_HASH
    candidate = password.encode()
    matches = len(candidate) <= MAX_PASSWORD_BYTES and bcrypt.checkpw(candidate, stored)
    if user and matches and user["role"] == ADMIN:
        _failures.pop(username, None)
        return True
    _failures[username] = (_failures.get(username, (0, 0.0))[0] + 1, time.monotonic())
    logger.warning("Admin login failed")
    return False


def is_admin(username: str | None) -> bool:
    """Current role from the database, so a deleted admin loses access at once."""
    user = database.get_user(username) if username else None
    return bool(user and user["role"] == ADMIN)


def check_password_rules(password: str) -> None:
    """Raises ValueError if a new password is too short or too long."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise ValueError(f"The password can be at most {MAX_PASSWORD_BYTES} bytes")


def create_user(username: str, password: str, role: str) -> None:
    """Raises ValueError with a message for the user if the account is not valid."""
    username = username.strip()
    if not username:
        raise ValueError("A username is required")
    if role not in ROLES:
        raise ValueError(f"Unknown role: {role}")
    check_password_rules(password)
    if not database.add_user(username, _hash(password), role):
        raise ValueError(f"The username '{username}' is taken")


def create_demo_admin() -> tuple[str, str | None]:
    """Create the demo admin. Returns (username, password if one was generated)."""
    chosen = os.environ.get("DEMO_ADMIN_PASSWORD")
    password = chosen or secrets.token_urlsafe(12)
    create_user(ADMIN, password, ADMIN)
    return ADMIN, None if chosen else password
