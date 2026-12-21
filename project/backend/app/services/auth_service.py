from typing import Any

from ..database import append_audit, transaction
from ..schemas import LoginRequest
from ..security import issue_token, public_user, verify_password
from ..utils import AppError, utc_now


def login(payload: LoginRequest, correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (payload.username.strip(),)).fetchone()
        if row is None or not verify_password(payload.password, row["password_hash"]):
            raise AppError(401, "AUTH_INVALID", "用户名或密码错误")
        user = dict(row)
        if not user["active"]:
            raise AppError(403, "ACCOUNT_DISABLED", "账号已停用")
        token, expires_at = issue_token(conn, user, correlation_id)
        append_audit(
            conn,
            user,
            "LOGIN",
            "SESSION",
            None,
            source_label=user["source_label"],
            correlation_id=correlation_id,
            details={"expires_at": expires_at},
        )
        return {
            "token": token,
            "access_token": token,
            "token_type": "Bearer",
            "expires_at": expires_at,
            "user": public_user(user),
            "correlation_id": correlation_id,
        }


def logout(actor: dict[str, Any], session_id: str, correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        now = utc_now()
        conn.execute("UPDATE sessions SET revoked_at=? WHERE id=? AND revoked_at IS NULL", (now, session_id))
        append_audit(
            conn,
            actor,
            "LOGOUT",
            "SESSION",
            session_id,
            source_label=actor["source_label"],
            correlation_id=correlation_id,
        )
    return {"logged_out": True, "correlation_id": correlation_id}