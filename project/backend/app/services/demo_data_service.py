import hashlib
import json
import threading
from typing import Any

from ..config import BACKEND_DIR
from ..utils import AppError, utc_now
from .demo_data_validator import validate_snapshot


DEMO_DATA_DIR = BACKEND_DIR.parent / "data"
DEMO_DATA_FILES = {
    "animation": dict,
    "regions": list,
    "sites": list,
    "dashboard": dict,
    "suggestions": list,
    "workorders": list,
    "forecasts": dict,
    "forecast_evaluations": dict,
    "observations": list,
    "simulation_cases": list,
    "reports": dict,
    "operations": dict,
}
MAX_DEMO_DATA_BYTES = 2 * 1024 * 1024

_snapshot_lock = threading.Lock()
_snapshot_fingerprint: tuple[Any, ...] | None = None
_snapshot_cache: dict[str, Any] | None = None


def _data_fingerprint() -> tuple[Any, ...]:

    parts: list[Any] = []
    for key in DEMO_DATA_FILES:
        path = DEMO_DATA_DIR / f"{key}.json"
        try:
            stat = path.stat()
        except OSError:
            parts.append((key, None))
            continue
        parts.append((key, stat.st_mtime_ns, stat.st_size))
    return tuple(parts)


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复字段：{key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"非法数值：{value}")


def _load_demo_file(key: str, expected_type: type) -> tuple[bytes, Any]:
    filename = f"{key}.json"
    path = DEMO_DATA_DIR / filename
    try:
        with path.open("rb") as stream:
            content = stream.read(MAX_DEMO_DATA_BYTES + 1)
    except FileNotFoundError as exc:
        raise AppError(503, "DEMO_DATA_UNAVAILABLE", f"data/{filename} 不存在，无法提供集中演示数据") from exc
    except OSError as exc:
        raise AppError(503, "DEMO_DATA_UNAVAILABLE", f"data/{filename} 读取失败") from exc
    if len(content) > MAX_DEMO_DATA_BYTES:
        raise AppError(500, "DEMO_DATA_INVALID", f"data/{filename} 超过 2 MiB 大小限制", {"file": f"data/{filename}", "path": "$"})
    try:
        text = content.decode("utf-8")
    except UnicodeError as exc:
        raise AppError(500, "DEMO_DATA_INVALID", f"data/{filename} 不是有效的 UTF-8 文件", {"file": f"data/{filename}", "path": "$"}) from exc
    try:
        data = json.loads(
            text,
            object_pairs_hook=_json_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError) as exc:
        raise AppError(500, "DEMO_DATA_INVALID", f"data/{filename} 不是合法 JSON：{exc}", {"file": f"data/{filename}", "path": "$"}) from exc
    if not isinstance(data, expected_type):
        type_name = "对象" if expected_type is dict else "数组"
        raise AppError(500, "DEMO_DATA_INVALID", f"data/{filename} 顶层必须是 JSON {type_name}", {"file": f"data/{filename}", "path": "$"})
    return content, data


def get_snapshot() -> dict[str, Any]:
    global _snapshot_fingerprint, _snapshot_cache
    fingerprint = _data_fingerprint()
    with _snapshot_lock:
        if _snapshot_cache is not None and fingerprint == _snapshot_fingerprint:
            return {**_snapshot_cache, "generated_at": utc_now()}
        snapshot: dict[str, Any] = {}
        revision = hashlib.sha256()
        for key, expected_type in DEMO_DATA_FILES.items():
            content, data = _load_demo_file(key, expected_type)
            revision.update(content)
            snapshot[key] = data
        validate_snapshot(snapshot)
        snapshot["generated_at"] = utc_now()
        snapshot["revision"] = revision.hexdigest()[:16]
        snapshot["refresh_interval_ms"] = 2000
        _snapshot_fingerprint = fingerprint
        _snapshot_cache = snapshot
        return dict(snapshot)