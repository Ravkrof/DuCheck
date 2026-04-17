"""
Authentication utilities for DuCheck.

Python 3.14.3 compatibility notes:
    - `passlib` (which depends on the removed-in-3.13 `crypt` module) has been
      swapped out for a direct `bcrypt` dependency.
    - `python-jose` has been replaced with `PyJWT`, which is actively
      maintained and works on modern Python.
    - `datetime.utcnow()` is deprecated — we use `datetime.now(timezone.utc)`.

A default admin account (`admin` / `admin123`) is created on first run if no
users exist; override via DUCHECK_DEFAULT_USER / DUCHECK_DEFAULT_PASS.
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

from core.database import db_read, db_write, log_action

ALGORITHM = "HS256"
TOKEN_TTL_MINUTES = int(os.environ.get("DUCHECK_TOKEN_TTL_MIN", "720"))  # 12 hours

_JWT_SECRET_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".jwt_secret",
)


def _get_or_create_jwt_secret() -> str:
    """Return a persistent HS256 secret, creating one on first run."""
    env_secret = os.environ.get("DUCHECK_JWT_SECRET")
    if env_secret:
        return env_secret
    if os.path.isfile(_JWT_SECRET_FILE):
        try:
            with open(_JWT_SECRET_FILE, "r", encoding="utf-8") as f:
                s = f.read().strip()
                if s:
                    return s
        except Exception:
            pass
    s = secrets.token_urlsafe(48)
    try:
        with open(_JWT_SECRET_FILE, "w", encoding="utf-8") as f:
            f.write(s)
        try:
            os.chmod(_JWT_SECRET_FILE, 0o600)
        except Exception:
            # Windows filesystems may not honour chmod.
            pass
    except Exception:
        pass
    return s


JWT_SECRET = _get_or_create_jwt_secret()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


# ---------------------------------------------------------------------------
# Password hashing (bcrypt)
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    """Produce a bcrypt hash for storage in users.password_hash."""
    if not isinstance(password, str):
        password = str(password)
    # bcrypt enforces a 72-byte limit on the input; truncate consistently.
    pwd_bytes = password.encode("utf-8")[:72]
    return bcrypt.hashpw(pwd_bytes, bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Compare a clear-text password against a stored bcrypt hash."""
    if not password_hash:
        return False
    try:
        pwd_bytes = str(password).encode("utf-8")[:72]
        hash_bytes = password_hash.encode("utf-8") if isinstance(password_hash, str) else password_hash
        return bcrypt.checkpw(pwd_bytes, hash_bytes)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# JWT access tokens
# ---------------------------------------------------------------------------
def create_access_token(*, user_id: int, username: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=TOKEN_TTL_MINUTES)).timestamp()),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm=ALGORITHM)
    # PyJWT < 2 returns bytes; normalise to str for both eras.
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return token


def decode_token(token: str) -> dict:
    return jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])


# ---------------------------------------------------------------------------
# Seed + dependency helpers
# ---------------------------------------------------------------------------
def seed_default_admin_if_empty() -> None:
    with db_read() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if count > 0:
        return
    default_user = os.environ.get("DUCHECK_DEFAULT_USER", "admin")
    default_pass = os.environ.get("DUCHECK_DEFAULT_PASS", "admin123")
    default_email = os.environ.get("DUCHECK_DEFAULT_EMAIL", "admin@ducheck.local")
    with db_write() as conn:
        conn.execute(
            "INSERT INTO users(username, email, password_hash, role) "
            "VALUES (?, ?, ?, 'admin')",
            (default_user, default_email, hash_password(default_pass)),
        )
    log_action(
        user_id=None, username="system", action="seed_admin",
        entity="user", entity_id=default_user,
        details=f"Default admin '{default_user}' created.",
    )


class CurrentUser:
    def __init__(self, id: int, username: str, role: str):
        self.id = id
        self.username = username
        self.role = role


def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
) -> CurrentUser:
    if not token:
        auth = request.headers.get("authorization") or request.headers.get("Authorization")
        if auth and auth.lower().startswith("bearer "):
            token = auth.split(None, 1)[1]
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = decode_token(token)
        user_id = int(payload.get("sub"))
        username = payload.get("username")
        role = payload.get("role", "user")
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    with db_read() as conn:
        row = conn.execute(
            "SELECT id, username, role FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User no longer exists")
    return CurrentUser(id=row["id"], username=row["username"], role=row["role"])


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return user
