from typing import Any

from ..config import get_settings
from ..database import append_audit, connect
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now
from .common import finish_workorder_write, insert_history, validate_source_write


def _integer(payload: dict[str, Any], key: str, minimum: int) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise AppError(422, "BUS_INPUT_INVALID", f"巴士独立聚合输入 {key} 必须是大于等于 {minimum} 的整数")
    return value


def serialize_assessment(row: Any) -> dict[str, Any]:
    item = row_dict(row)
    item["input_snapshot"] = json_value(item.pop("input_snapshot_json"), {})
    item["real_plan_modified"] = False
    item["bicycle_inventory_used"] = False
    return item


def create_bus_assessment(
    conn: Any,
    site_id: str,
    payload: dict[str, Any],
    actor: dict[str, Any],
    source_label: str,
    source_run_id: str,
    correlation_id: str,
) -> dict[str, Any]:
    validate_source_write(source_label)
    site = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    if site is None:
        raise AppError(404, "SITE_NOT_FOUND", "巴士枢纽站点不存在")
    passengers = _integer(payload, "aggregate_passengers", 0)
    capacity = _integer(payload, "vehicle_capacity", 1)
    trips = _integer(payload, "scheduled_trips", 1)
    interval = _integer(payload, "interval_minutes", 1)
    schedule_version = str(payload.get("schedule_version", "demo-bus-schedule-v1")).strip()
    if not schedule_version:
        raise AppError(422, "BUS_INPUT_INVALID", "巴士班次资料版本不能为空")
    pressure = round(passengers / (capacity * trips), 6)
    if pressure > 1:
        recommendation = "独立聚合客流超过既有运力，建议人工复核增加班次或运力；不自动修改真实班车计划。"
    elif pressure >= 0.85:
        recommendation = "独立聚合客流接近既有运力，建议人工复核缩短班次间隔；不自动修改真实班车计划。"
    else:
        recommendation = "独立聚合客流处于既有运力范围内，维持人工监测，不生成真实车辆动作。"
    now = utc_now()
    risk_id = new_id("RISK")
    workorder_id = new_id("WO")
    assessment_id = new_id("BUS")
    snapshot = {
        "privacy_level": "AGGREGATED",
        "aggregate_passengers": passengers,
        "vehicle_capacity": capacity,
        "scheduled_trips": trips,
        "interval_minutes": interval,
        "schedule_version": schedule_version,
        "date_type": str(payload.get("date_type", "WORKDAY")),
        "bicycle_inventory_used": False,
        "thresholds": {"review": 0.85, "over_capacity": 1.0, "status": "PROPOSED"},
    }
    conn.execute(
        """INSERT INTO risk_events(id,site_id,risk_type,status,occurrence_count,suggestion_id,decision_snapshot_json,input_snapshot_json,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (risk_id, site_id, "BUS_PRESSURE", "PENDING_REVIEW", 1, None, json_text([{"check": "INDEPENDENT_BUS_INPUT", "passed": True}, {"check": "BICYCLE_INVENTORY_USED", "passed": False}, {"check": "REAL_PLAN_MODIFICATION", "passed": False}]), json_text(snapshot), now, source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
    )
    workorder = {
        "id": workorder_id,
        "suggestion_id": None,
        "workorder_type": "BUS_CAPACITY_REVIEW",
        "source_site_id": None,
        "target_site_id": None,
        "route_id": None,
        "suggested_quantity": 0,
        "status": "PENDING_REVIEW",
        "assigned_to": None,
        "executor_id": None,
        "cancel_reason": None,
        "in_transit_disposition": None,
        "source_run_id": source_run_id,
        "source_label": source_label,
        "environment_kind": get_settings().environment_kind,
        "correlation_id": correlation_id,
        "created_at": now,
        "updated_at": now,
    }
    conn.execute(
        """INSERT INTO workorders(id,suggestion_id,workorder_type,source_site_id,target_site_id,route_id,suggested_quantity,status,assigned_to,executor_id,cancel_reason,in_transit_disposition,source_run_id,source_label,environment_kind,correlation_id,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        tuple(workorder.values()),
    )
    conn.execute(
        """INSERT INTO bus_assessments(id,risk_event_id,workorder_id,site_id,input_snapshot_json,passenger_count,vehicle_capacity,trips,pressure_ratio,recommendation,parameter_status,source_run_id,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (assessment_id, risk_id, workorder_id, site_id, json_text(snapshot), passengers, capacity, trips, pressure, recommendation, "PROPOSED", source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
    )
    insert_history(conn, workorder, actor, "SUBMIT_REVIEW", None, "PENDING_REVIEW", "独立巴士客流建议提交人工审核", correlation_id)
    finish_workorder_write(conn, actor, "SUBMIT_REVIEW", workorder, None, "巴士运力人工复核", correlation_id, {"assessment_id": assessment_id, "inventory_changed": False, "real_plan_modified": False})
    append_audit(conn, actor, "BUS_EVALUATE", "BUS_ASSESSMENT", assessment_id, source_label=source_label, correlation_id=correlation_id, details={"pressure_ratio": pressure, "bicycle_inventory_used": False, "real_plan_modified": False})
    assessment = serialize_assessment(conn.execute("SELECT * FROM bus_assessments WHERE id=?", (assessment_id,)).fetchone())
    return {"assessment": assessment, "risk_event_id": risk_id, "workorder_id": workorder_id, "inventory_changed": False, "real_plan_modified": False}


def list_assessments() -> dict[str, Any]:
    conn = connect()
    try:
        items = [serialize_assessment(row) for row in conn.execute("SELECT * FROM bus_assessments ORDER BY created_at DESC,rowid DESC").fetchall()]
    finally:
        conn.close()
    return {"items": items, "count": len(items), "correlation_id": current_correlation_id()}