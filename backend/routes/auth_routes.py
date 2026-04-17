from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.auth import (
    CurrentUser,
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    verify_password,
)
from core.database import db_read, db_write, log_action, now_iso

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=40)
    password: str = Field(..., min_length=6, max_length=128)
    email: str | None = None
    role: str = "user"


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest):
    with db_read() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, role, email FROM users WHERE username = ?",
            (body.username,),
        ).fetchone()

    if not row or not verify_password(body.password, row["password_hash"]):
        log_action(user_id=None, username=body.username, action="login_failed",
                   entity="user", entity_id=body.username, details="Invalid credentials")
        raise HTTPException(status_code=401, detail="Invalid username or password")

    with db_write() as conn:
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso(), row["id"]))

    token = create_access_token(user_id=row["id"], username=row["username"], role=row["role"])
    log_action(user_id=row["id"], username=row["username"], action="login", entity="user", entity_id=str(row["id"]))

    return LoginResponse(
        access_token=token,
        user={"id": row["id"], "username": row["username"], "role": row["role"], "email": row["email"]},
    )


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    with db_read() as conn:
        row = conn.execute("SELECT id, username, email, role, created_at, last_login_at FROM users WHERE id = ?",
                           (user.id,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return dict(row)


@router.post("/register")
def register(body: RegisterRequest, admin: CurrentUser = Depends(require_admin)):
    role = body.role if body.role in {"user", "admin"} else "user"
    with db_read() as conn:
        exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (body.username,)).fetchone()
    if exists:
        raise HTTPException(400, "Username already in use")
    with db_write() as conn:
        conn.execute(
            "INSERT INTO users(username, email, password_hash, role) VALUES (?, ?, ?, ?)",
            (body.username, body.email, hash_password(body.password), role),
        )
    log_action(user_id=admin.id, username=admin.username, action="register_user",
               entity="user", entity_id=body.username, details=f"role={role}")
    return {"ok": True}


@router.post("/logout")
def logout(user: CurrentUser = Depends(get_current_user)):
    log_action(user_id=user.id, username=user.username, action="logout", entity="user", entity_id=str(user.id))
    return {"ok": True}
