import json
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any


_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def current_correlation_id() -> str:
    value = _correlation_id.get()
    if value:
        return value
    return new_id("CORR")


def set_correlation_id(value: str) -> None:
    _correlation_id.set(value)


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def json_value(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    return json.loads(value)


def row_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}