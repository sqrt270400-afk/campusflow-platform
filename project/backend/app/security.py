import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import Depends, Header, Request

from .config import get_settings
from .utils import AppError, new_id, utc_now


SESSION_COOKIE = "campusflow_session"


def hash_password(password: str) -> str:
    iterations = get_settings().pbkdf2_iterations
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_text, salt_hex, expected_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations_text),
        )
        return hmac.compare_digest(digest.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_token(conn: Any, user: dict[str, Any], correlation_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=get_settings().session_hours)).isoformat(timespec="microseconds")
    conn.execute(
        """INSERT INTO sessions(id,user_id,token_hash,expires_at,revoked_at,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            new_id("SES"),
            user["id"],
            token_digest(token),
            expires_at,
            None,
            user["source_label"],
            get_settings().environment_kind,
            correlation_id,
            utc_now(),
        ),
    )
    return token, expires_at


def resolve_token(token: str) -> dict[str, Any]:
    from .database import fetch_one

    row = fetch_one(
        """SELECT u.id,u.username,u.display_name,u.role,u.active,u.capacity,u.source_label,u.environment_kind,u.correlation_id,
        s.id AS session_id,s.expires_at,s.revoked_at
        FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?""",
        (token_digest(token),),
    )
    if row is None or row["revoked_at"] is not None or not row["active"]:
        raise AppError(401, "AUTH_INVALID", "登录凭证无效或已注销")
    if row["expires_at"] <= utc_now():
        raise AppError(401, "AUTH_EXPIRED", "登录凭证已过期")
    if row["environment_kind"] != get_settings().environment_kind:
        raise AppError(403, "ENVIRONMENT_FORBIDDEN", "凭证不属于当前运行域")
    result = dict(row)
    result.pop("expires_at", None)
    result.pop("revoked_at", None)
    return result


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "role": user["role"],
        "active": bool(user["active"]),
        "capacity": user.get("capacity", 0),
        "source_label": user["source_label"],
        "environment_kind": user["environment_kind"],
    }


def get_current_user(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    token = ""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
    elif authorization:
        raise AppError(401, "AUTH_INVALID", "认证头必须使用 Bearer 方案")
    else:
        token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        raise AppError(401, "AUTH_REQUIRED", "请提供有效登录凭证")
    user = resolve_token(token)
    request.state.user = user
    request.state.session_id = user["session_id"]
    return user


def require_roles(*roles: str) -> Callable[..., Any]:
    def dependency(request: Request, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        request.state.user = user
        if user["role"] not in roles:
            raise AppError(
                403,
                "RBAC_FORBIDDEN" if user["role"] != "RO" else "READ_ONLY_FORBIDDEN",
                "当前角色无权执行该写操作" if user["role"] == "RO" else "当前角色无权执行该操作",
                {"required_roles": list(roles), "actual_role": user["role"]},
            )
        return user

    return dependency