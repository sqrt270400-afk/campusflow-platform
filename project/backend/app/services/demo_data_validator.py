import math
import re
from datetime import datetime
from typing import Any

from ..utils import AppError


SOURCE_LABELS = {"REAL", "SIMULATED", "REPLAY"}
RISK_LEVELS = {"NORMAL", "MEDIUM", "HIGH", "CRITICAL"}
QUALITY_STATUSES = {"VALID", "STALE", "LOW_CONFIDENCE", "BLURRY", "OCCLUDED"}
SUGGESTION_STATUSES = {"PENDING_REVIEW", "PENDING", "PROPOSED", "APPROVED", "COMPLETED", "CANCELLED", "EXPIRED"}
WORKORDER_STATUSES = {
    "PENDING_REVIEW",
    "PENDING_ASSIGNMENT",
    "PENDING_ACCEPTANCE",
    "IN_PROGRESS",
    "PENDING_VERIFICATION",
    "COMPLETED",
    "CANCELLED",
    "REJECTED",
}
WORKORDER_TYPES = {"BIKE_TRANSFER", "BUS_CAPACITY_REVIEW", "INVENTORY_CORRECTION", "DEVICE_REVIEW"}
FORECAST_HORIZONS = {5, 15, 30}
IMAGE_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\.(?:jpg|jpeg|png|webp)", re.IGNORECASE)
VIDEO_NAME_PATTERN = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*\.mp4")


def _fail(file: str, path: str, message: str) -> None:
    raise AppError(500, "DEMO_DATA_INVALID", f"{file} {path}：{message}", {"file": file, "path": path})


def _child(path: str, key: str) -> str:
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        return f"{path}.{key}"
    return f"{path}[{key!r}]"


def _object(value: Any, file: str, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(file, path, "必须是对象")
    return value


def _array(value: Any, file: str, path: str) -> list[Any]:
    if not isinstance(value, list):
        _fail(file, path, "必须是数组")
    return value


def _required(item: dict[str, Any], key: str, file: str, path: str) -> Any:
    if key not in item:
        _fail(file, _child(path, key), "缺少必填字段")
    return item[key]


def _string(value: Any, file: str, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(file, path, "必须是非空字符串")
    return value


def _required_string(item: dict[str, Any], key: str, file: str, path: str) -> str:
    return _string(_required(item, key, file, path), file, _child(path, key))


def _number(value: Any, file: str, path: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        _fail(file, path, "必须是有限数值")
    return value


def _required_number(item: dict[str, Any], key: str, file: str, path: str) -> int | float:
    return _number(_required(item, key, file, path), file, _child(path, key))


def _non_negative_int(value: Any, file: str, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _fail(file, path, "必须是非负整数")
    return value


def _required_non_negative_int(item: dict[str, Any], key: str, file: str, path: str) -> int:
    return _non_negative_int(_required(item, key, file, path), file, _child(path, key))


def _nullable_number(value: Any, file: str, path: str) -> int | float | None:
    if value is None:
        return None
    return _number(value, file, path)


def _enum(value: Any, allowed: set[str], file: str, path: str) -> str:
    text = _string(value, file, path)
    if text not in allowed:
        _fail(file, path, f"必须是以下值之一：{', '.join(sorted(allowed))}")
    return text


def _required_enum(item: dict[str, Any], key: str, allowed: set[str], file: str, path: str) -> str:
    return _enum(_required(item, key, file, path), allowed, file, _child(path, key))


def _optional_enum(item: dict[str, Any], key: str, allowed: set[str], file: str, path: str) -> str | None:
    if key not in item:
        return None
    return _enum(item[key], allowed, file, _child(path, key))


def _optional_string(item: dict[str, Any], key: str, file: str, path: str) -> str | None:
    if key not in item:
        return None
    return _string(item[key], file, _child(path, key))


def _optional_iso_time(item: dict[str, Any], key: str, file: str, path: str) -> datetime | None:
    if key not in item or item[key] is None:
        return
    value = item[key]
    field_path = _child(path, key)
    if not isinstance(value, str):
        _fail(file, field_path, "必须是有效 ISO 时间")
    if not value.strip():
        return
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        _fail(file, field_path, "必须是有效 ISO 时间")


def _unique(value: str, seen: set[str], file: str, path: str, label: str) -> None:
    if value in seen:
        _fail(file, path, f"{label}重复：{value}")
    seen.add(value)


def _section(snapshot: dict[str, Any], key: str, expected_type: type) -> Any:
    file = f"data/{key}.json"
    if key not in snapshot:
        _fail(file, "$", "集中快照缺少该数据文件内容")
    value = snapshot[key]
    if expected_type is dict:
        return _object(value, file, "$")
    return _array(value, file, "$")


def _validate_sites(sites: list[Any]) -> tuple[set[str], set[str]]:
    file = "data/sites.json"
    site_ids: set[str] = set()
    site_names: set[str] = set()
    for index, value in enumerate(sites):
        path = f"$[{index}]"
        site = _object(value, file, path)
        site_id = _required_string(site, "id", file, path)
        name = _required_string(site, "name", file, path)
        _unique(site_id, site_ids, file, _child(path, "id"), "站点 ID")
        _unique(name, site_names, file, _child(path, "name"), "站点名称")
        for key in ("x", "y"):
            coordinate = _required_number(site, key, file, path)
            if not 0 <= coordinate <= 100:
                _fail(file, _child(path, key), "必须位于 0 到 100 之间")
        capacity = _required_number(site, "capacity", file, path)
        if capacity <= 0:
            _fail(file, _child(path, "capacity"), "必须大于 0")
        for key in ("current_quantity", "ai_observed_count"):
            quantity = _required_number(site, key, file, path)
            if not 0 <= quantity <= capacity:
                _fail(file, _child(path, key), "必须位于 0 到 capacity 之间")
        safety_stock = _required_number(site, "safety_stock", file, path)
        if safety_stock < 0:
            _fail(file, _child(path, "safety_stock"), "必须大于或等于 0")
        _required_enum(site, "source_label", SOURCE_LABELS, file, path)
        _optional_enum(site, "risk_level", RISK_LEVELS, file, path)
        _optional_enum(site, "quality_status", QUALITY_STATUSES, file, path)
        _optional_iso_time(site, "updated_at", file, path)
    return site_ids, site_names


def _validate_regions(regions: list[Any], site_ids: set[str]) -> None:
    file = "data/regions.json"
    region_ids: set[str] = set()
    video_names: set[str] = set()
    for index, value in enumerate(regions):
        path = f"$[{index}]"
        region = _object(value, file, path)
        region_id = _required_string(region, "id", file, path)
        _required_string(region, "name", file, path)
        _unique(region_id, region_ids, file, _child(path, "id"), "区域 ID")
        if "image_name" in region or "map_point" not in region:
            image_name = _required_string(region, "image_name", file, path)
            if not IMAGE_NAME_PATTERN.fullmatch(image_name):
                _fail(file, _child(path, "image_name"), "只能是简单 .jpg、.jpeg、.png 或 .webp 文件名")
        if "site_id" in region or "map_point" not in region:
            site_id = _required_string(region, "site_id", file, path)
            if site_id not in site_ids:
                _fail(file, _child(path, "site_id"), f"引用的站点不存在：{site_id}")
        if "map_point" not in region:
            continue
        video_name = _required_string(region, "video_name", file, path)
        if not VIDEO_NAME_PATTERN.fullmatch(video_name):
            _fail(file, _child(path, "video_name"), "使用小写拼音、数字和下划线构成的 .mp4 文件名")
        _unique(video_name, video_names, file, _child(path, "video_name"), "地图点位录像名")
        point_path = _child(path, "map_point")
        point = _object(region["map_point"], file, point_path)
        x, y, width, height = [_required_number(point, key, file, point_path) for key in ("x", "y", "width", "height")]
        if not (0 < width <= 2 * min(x, 100 - x) and 0 < height <= 2 * min(y, 100 - y)):
            _fail(file, point_path, "标签的中心和范围必须位于底图之内")
        if "scenario" in point:
            scenario_path = _child(point_path, "scenario")
            scenario = _object(point["scenario"], file, scenario_path)
            sx, sy, intensity = [_required_number(scenario, key, file, scenario_path) for key in ("x", "y", "intensity")]
            if not (0 <= sx <= 100 and 0 <= sy <= 100 and 0 <= intensity <= 60):
                _fail(file, scenario_path, "热区坐标须为百分比，强度须在 0 至 60 之间")


def _validate_dashboard(dashboard: dict[str, Any], site_ids: set[str]) -> None:
    file = "data/dashboard.json"
    summary = _required(dashboard, "summary", file, "$")
    _object(summary, file, "$.summary")
    for key in ("routes", "events", "bus_lines"):
        _array(_required(dashboard, key, file, "$"), file, f"$.{key}")
    route_ids: set[str] = set()
    for index, value in enumerate(dashboard["routes"]):
        path = f"$.routes[{index}]"
        route = _object(value, file, path)
        route_id = _required_string(route, "id", file, path)
        _unique(route_id, route_ids, file, _child(path, "id"), "路线 ID")
        for key in ("source_site_id", "target_site_id"):
            site_id = _required_string(route, key, file, path)
            if site_id not in site_ids:
                _fail(file, _child(path, key), f"引用的站点不存在：{site_id}")
        if not isinstance(_required(route, "is_open", file, path), bool):
            _fail(file, _child(path, "is_open"), "必须是布尔值")


def _validate_transfers(items: list[Any], file: str, site_ids: set[str], suggestion: bool) -> None:
    ids: set[str] = set()
    for index, value in enumerate(items):
        path = f"$[{index}]"
        item = _object(value, file, path)
        item_id = _required_string(item, "id", file, path)
        _unique(item_id, ids, file, _child(path, "id"), "记录 ID")
        site_references = {}
        for key in ("source_site_id", "target_site_id"):
            site_id = _required_string(item, key, file, path)
            if site_id not in site_ids:
                _fail(file, _child(path, key), f"引用的站点不存在：{site_id}")
            site_references[key] = site_id
        quantity = _required_non_negative_int(item, "quantity", file, path)
        for key in ("suggested_quantity", "planned_quantity", "actual_quantity"):
            if key in item:
                _non_negative_int(item[key], file, _child(path, key))
        statuses = SUGGESTION_STATUSES if suggestion else WORKORDER_STATUSES
        _optional_enum(item, "status", statuses, file, path)
        _optional_enum(item, "source_label", SOURCE_LABELS, file, path)
        _optional_string(item, "source", file, path)
        workorder_type = _optional_enum(item, "workorder_type", WORKORDER_TYPES, file, path)
        if suggestion and workorder_type is None:
            workorder_type = "BIKE_TRANSFER"
        if workorder_type == "BIKE_TRANSFER" and quantity > 0 and site_references["source_site_id"] == site_references["target_site_id"]:
            _fail(file, _child(path, "target_site_id"), "BIKE_TRANSFER 数量大于 0 时起终站点必须不同")
        for key in ("valid_until", "created_at", "updated_at"):
            _optional_iso_time(item, key, file, path)


def _validate_forecasts(forecasts: dict[str, Any], site_ids: set[str]) -> None:
    file = "data/forecasts.json"
    forecast_ids: set[str] = set()
    for site_key, value in forecasts.items():
        group_path = _child("$", site_key)
        if site_key not in site_ids:
            _fail(file, group_path, f"字典 key 对应的站点不存在：{site_key}")
        entries = _array(value, file, group_path)
        batch_windows: set[tuple[datetime | None, int]] = set()
        for index, entry_value in enumerate(entries):
            path = f"{group_path}[{index}]"
            forecast = _object(entry_value, file, path)
            forecast_id = _required_string(forecast, "id", file, path)
            site_id = _required_string(forecast, "site_id", file, path)
            _unique(forecast_id, forecast_ids, file, _child(path, "id"), "预测 ID")
            if site_id != site_key:
                _fail(file, _child(path, "site_id"), f"必须与字典 key 一致：{site_key}")
            if site_id not in site_ids:
                _fail(file, _child(path, "site_id"), f"引用的站点不存在：{site_id}")
            horizon = _required_non_negative_int(forecast, "horizon_minutes", file, path)
            if horizon not in FORECAST_HORIZONS:
                _fail(file, _child(path, "horizon_minutes"), "只能是 5、15 或 30")
            batch = _optional_iso_time(forecast, "generated_at", file, path)
            if (batch, horizon) in batch_windows:
                _fail(file, _child(path, "horizon_minutes"), f"同站同批次预测周期重复：{horizon}")
            batch_windows.add((batch, horizon))
            for key in ("projected_quantity", "net_inflow", "net_outflow"):
                number = _required_number(forecast, key, file, path)
                if number < 0:
                    _fail(file, _child(path, key), "必须大于或等于 0")
            _required_string(forecast, "source_label", file, path)
            _required_string(forecast, "status", file, path)
            _optional_string(forecast, "source", file, path)
            _optional_iso_time(forecast, "target_time", file, path)


def _validate_forecast_evaluations(evaluations: dict[str, Any], site_ids: set[str]) -> None:
    file = "data/forecast_evaluations.json"
    for site_id, value in evaluations.items():
        path = _child("$", site_id)
        if site_id not in site_ids:
            _fail(file, path, f"引用的站点不存在：{site_id}")
        evaluation = _object(value, file, path)
        _required_non_negative_int(evaluation, "sample_count", file, path)
        if "formal_passed" not in evaluation:
            _fail(file, _child(path, "formal_passed"), "缺少必填字段")
        if evaluation["formal_passed"] is not None and not isinstance(evaluation["formal_passed"], bool):
            _fail(file, _child(path, "formal_passed"), "只能是布尔值或 null")
        _optional_string(evaluation, "status", file, path)
        _optional_iso_time(evaluation, "updated_at", file, path)


def _validate_observations(observations: list[Any], site_ids: set[str]) -> None:
    file = "data/observations.json"
    observation_ids: set[str] = set()
    for index, value in enumerate(observations):
        path = f"$[{index}]"
        observation = _object(value, file, path)
        observation_id = _required_string(observation, "id", file, path)
        site_id = _required_string(observation, "site_id", file, path)
        _unique(observation_id, observation_ids, file, _child(path, "id"), "观测 ID")
        if site_id not in site_ids:
            _fail(file, _child(path, "site_id"), f"引用的站点不存在：{site_id}")
        _required_non_negative_int(observation, "count", file, path)
        confidence = _required_number(observation, "confidence", file, path)
        if not 0 <= confidence <= 1:
            _fail(file, _child(path, "confidence"), "必须位于 0 到 1 之间")
        _required_string(observation, "processing_method", file, path)
        _required_string(observation, "source_label", file, path)
        _optional_enum(observation, "quality_status", QUALITY_STATUSES, file, path)
        _optional_iso_time(observation, "observed_at", file, path)
        for key in ("detections", "calibration_history"):
            if key in observation:
                _array(observation[key], file, _child(path, key))
        if "calibrated_count" in observation and observation["calibrated_count"] is not None:
            _non_negative_int(observation["calibrated_count"], file, _child(path, "calibrated_count"))


def _validate_simulation_cases(cases: list[Any]) -> None:
    file = "data/simulation_cases.json"
    case_ids: set[str] = set()
    for index, value in enumerate(cases):
        path = f"$[{index}]"
        case = _object(value, file, path)
        case_id = _required_string(case, "id", file, path)
        _unique(case_id, case_ids, file, _child(path, "id"), "案例 ID")
        for key in ("name", "description", "version", "source_label"):
            _required_string(case, key, file, path)
        speed = _required_number(case, "speed", file, path)
        if speed <= 0:
            _fail(file, _child(path, "speed"), "必须大于 0")
        _required_non_negative_int(case, "seed", file, path)
        if "random_seed" in case:
            _non_negative_int(case["random_seed"], file, _child(path, "random_seed"))
        _array(_required(case, "expected_assertions", file, path), file, _child(path, "expected_assertions"))
        events = _array(_required(case, "events", file, path), file, _child(path, "events"))
        for event_index, event_value in enumerate(events):
            event_path = f"{_child(path, 'events')}[{event_index}]"
            event = _object(event_value, file, event_path)
            _required_non_negative_int(event, "minute", file, event_path)
            for key in ("inflow", "outflow"):
                if key in event:
                    _non_negative_int(event[key], file, _child(event_path, key))
            _optional_enum(event, "quality_status", QUALITY_STATUSES, file, event_path)


def _validate_reports(reports: dict[str, Any]) -> None:
    file = "data/reports.json"
    _object(_required(reports, "summary", file, "$"), file, "$.summary")
    items = _array(_required(reports, "items", file, "$"), file, "$.items")
    for index, value in enumerate(items):
        path = f"$.items[{index}]"
        report = _object(value, file, path)
        _required_string(report, "source_label", file, path)


def _validate_operations(operations: dict[str, Any]) -> None:
    file = "data/operations.json"
    metrics = _array(_required(operations, "metrics", file, "$"), file, "$.metrics")
    metric_codes: set[str] = set()
    for index, value in enumerate(metrics):
        path = f"$.metrics[{index}]"
        metric = _object(value, file, path)
        code = _required_string(metric, "code", file, path)
        _unique(code, metric_codes, file, _child(path, "code"), "指标 code")
        metric_value = _required(metric, "value", file, path)
        if metric_value is not None and not isinstance(metric_value, (str, bool)):
            _nullable_number(metric_value, file, _child(path, "value"))
        _required_string(metric, "status", file, path)
        _optional_iso_time(metric, "updated_at", file, path)
    for key in ("technical_logs", "business_logs", "audit_logs"):
        logs = _array(_required(operations, key, file, "$"), file, f"$.{key}")
        for index, value in enumerate(logs):
            path = f"$.{key}[{index}]"
            log = _object(value, file, path)
            _optional_iso_time(log, "created_at", file, path)
    _optional_iso_time(operations, "updated_at", file, "$")


def _validate_animation(animation: dict[str, Any]) -> None:
    file = "data/animation.json"
    offsets = _array(_required(animation, "inventory_offsets", file, "$"), file, "$.inventory_offsets")
    if not offsets:
        _fail(file, "$.inventory_offsets", "必须是非空数组")
    if len(offsets) > 100:
        _fail(file, "$.inventory_offsets", "长度不能超过 100")
    for index, value in enumerate(offsets):
        _number(value, file, f"$.inventory_offsets[{index}]")


def validate_snapshot(data: Any) -> None:
    snapshot = _object(data, "data/snapshot.json", "$")
    sites = _section(snapshot, "sites", list)
    regions = _section(snapshot, "regions", list)
    dashboard = _section(snapshot, "dashboard", dict)
    suggestions = _section(snapshot, "suggestions", list)
    workorders = _section(snapshot, "workorders", list)
    forecasts = _section(snapshot, "forecasts", dict)
    forecast_evaluations = _section(snapshot, "forecast_evaluations", dict)
    observations = _section(snapshot, "observations", list)
    simulation_cases = _section(snapshot, "simulation_cases", list)
    reports = _section(snapshot, "reports", dict)
    operations = _section(snapshot, "operations", dict)
    animation = _section(snapshot, "animation", dict)
    site_ids, _ = _validate_sites(sites)
    _validate_regions(regions, site_ids)
    _validate_dashboard(dashboard, site_ids)
    _validate_transfers(suggestions, "data/suggestions.json", site_ids, True)
    _validate_transfers(workorders, "data/workorders.json", site_ids, False)
    _validate_forecasts(forecasts, site_ids)
    _validate_forecast_evaluations(forecast_evaluations, site_ids)
    _validate_observations(observations, site_ids)
    _validate_simulation_cases(simulation_cases)
    _validate_reports(reports)
    _validate_operations(operations)
    _validate_animation(animation)
