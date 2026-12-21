import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..schemas import DispatchParametersRequest
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now
from .common import validate_source_write, with_suggestion_label


def _parameters(conn: Any) -> dict[str, Any]:
    rows = conn.execute("SELECT key,value_json,unit,version,status FROM settings WHERE (key LIKE 'dispatch.%' OR key IN ('forecast.recent_window_size','forecast.sensitivity','forecast.baseline_version')) AND environment_kind=?", (get_settings().environment_kind,)).fetchall()
    result: dict[str, Any] = {}
    for row in rows:
        result[row["key"]] = {"value": json_value(row["value_json"]), "unit": row["unit"], "version": row["version"], "status": row["status"]}
    return result


def dispatch_parameters() -> dict[str, Any]:
    conn = connect()
    try:
        return _parameters(conn)
    finally:
        conn.close()


def update_dispatch_parameters(payload: DispatchParametersRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    if payload.minimum_quantity > payload.max_task_quantity:
        raise AppError(422, "DISPATCH_QUANTITY_RANGE", "最小调拨量不能超过单任务上限")
    if not payload.reason.strip():
        raise AppError(422, "PARAMETER_REASON_REQUIRED", "请填写修改原因")
    setting_keys = {
        "consecutive_k": "dispatch.consecutive_k", "minimum_quantity": "dispatch.minimum_quantity",
        "duration_minutes": "dispatch.duration_minutes", "cooldown_minutes": "dispatch.cooldown_minutes",
        "max_task_quantity": "dispatch.max_task_quantity", "suggestion_valid_minutes": "dispatch.suggestion_valid_minutes",
        "route_travel_weight": "dispatch.route_travel_weight", "route_distance_weight": "dispatch.route_distance_weight",
        "route_cost_weight": "dispatch.route_cost_weight", "forecast_recent_window": "forecast.recent_window_size",
        "forecast_sensitivity": "forecast.sensitivity",
    }
    changes = {setting_keys[key]: value for key, value in payload.model_dump(exclude={"expected_version", "reason"}, exclude_none=True).items() if key in setting_keys}
    env = get_settings().environment_kind
    source = "REAL" if env == "PROD" else "SIMULATED"
    with transaction() as conn:
        current = _parameters(conn)
        if current["dispatch.consecutive_k"]["version"] != payload.expected_version:
            raise AppError(409, "DISPATCH_PARAMETERS_STALE", "调度参数已变化，请刷新后重新核对")
        before = {key: current[key]["value"] for key in changes}
        if changes != before:
            version = new_id("dispatch")
            conn.executemany("UPDATE settings SET value_json=?,version=?,updated_at=?,correlation_id=? WHERE key=? AND environment_kind=?",
                             [(json_text(value), version, utc_now(), correlation_id, key, env) for key, value in changes.items()])
            append_audit(conn, actor, "UPDATE_PARAMETERS", "DISPATCH", version, reason=payload.reason.strip(), source_label=source,
                         correlation_id=correlation_id, details={"before": before, "after": changes})
            append_outbox(conn, "dispatch.parameters_updated", {"version": version}, source, correlation_id)
        return _parameters(conn)


def _elapsed_seconds(start: str, end: datetime) -> float:
    return max(0.0, (end - datetime.fromisoformat(start)).total_seconds())


def evaluate_dispatch(
    site_id: str,
    actor: dict[str, Any],
    source_label: str | None = None,
    source_run_id: str = "default",
    correlation_id: str | None = None,
) -> dict[str, Any]:
    correlation_id = correlation_id or current_correlation_id()
    with transaction() as conn:
        site_row = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
        if site_row is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        site = row_dict(site_row)
        source = source_label or site["source_label"]
        validate_source_write(source)
        parameters = _parameters(conn)
        k = int(parameters["dispatch.consecutive_k"]["value"])
        minimum = int(parameters["dispatch.minimum_quantity"]["value"])
        duration_minutes = int(parameters["dispatch.duration_minutes"]["value"])
        cooldown_minutes = int(parameters["dispatch.cooldown_minutes"]["value"])
        max_task = int(parameters["dispatch.max_task_quantity"]["value"])
        travel_weight = float(parameters.get("dispatch.route_travel_weight", {"value": 1})["value"])
        distance_weight = float(parameters.get("dispatch.route_distance_weight", {"value": 0})["value"])
        cost_weight = float(parameters.get("dispatch.route_cost_weight", {"value": 0})["value"])
        valid_minutes = int(parameters.get("dispatch.suggestion_valid_minutes", {"value": 30})["value"])
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="microseconds")
        checks: list[dict[str, Any]] = []
        risk_type = "MONITORING"
        occurrence = 1

        def save_risk(status: str, suggestion_id: str | None = None, input_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
            risk_id = new_id("RISK")
            snapshot = input_snapshot or {"site_id": site_id, "current_quantity": site["current_quantity"], "target_quantity": site["target_quantity"], "quality_status": site["quality_status"], "site_version": site["version"]}
            conn.execute(
                """INSERT INTO risk_events(id,site_id,risk_type,status,occurrence_count,suggestion_id,decision_snapshot_json,input_snapshot_json,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (risk_id, site_id, risk_type, status, occurrence, suggestion_id, json_text(checks), json_text(snapshot), now, source_run_id, source, get_settings().environment_kind, correlation_id, now),
            )
            risk = row_dict(conn.execute("SELECT * FROM risk_events WHERE id=?", (risk_id,)).fetchone())
            risk["decision_snapshot"] = json_value(risk.pop("decision_snapshot_json"), [])
            risk["input_snapshot"] = json_value(risk.pop("input_snapshot_json"), {})
            append_outbox(conn, "risk.evaluated", risk, source, correlation_id, source_run_id)
            return risk

        def result(status: str, suggestion: dict[str, Any] | None = None, existing_suggestion_id: str | None = None) -> dict[str, Any]:
            risk = save_risk(status, existing_suggestion_id or (suggestion or {}).get("id"))
            append_audit(conn, actor, "EVALUATE", "DISPATCH", site_id, source_label=source, correlation_id=correlation_id, details={"status": status, "risk_event_id": risk["id"], "suggestion_id": (suggestion or {}).get("id"), "parameter_status": "PROPOSED"})
            return {"status": status, "risk_event": risk, "evaluation": {"checks": checks, "occurrence_count": occurrence, "parameters": parameters, "decision_order": ["DATA_VALIDITY", "QUALITY", "THRESHOLD", "CONSECUTIVE", "DURATION", "MINIMUM_QUANTITY", "DEDUPLICATION", "COOLDOWN", "CANDIDATE", "RESOURCE_CONSTRAINTS", "MANUAL_REVIEW"]}, "suggestion": suggestion, "workorder_created": False, "correlation_id": correlation_id}

        data_valid = site["status"] == "ENABLED" and bool(site["last_valid_at"])
        checks.append({"check": "DATA_VALIDITY", "passed": data_valid, "site_status": site["status"], "last_valid_at": site["last_valid_at"]})
        if not data_valid:
            risk_type = "DATA_QUALITY"
            return result("BLOCKED_DATA")
        quality_valid = site["quality_status"] == "VALID"
        checks.append({"check": "QUALITY", "passed": quality_valid, "quality_status": site["quality_status"], "low_quality_action": "MANUAL_REVIEW"})
        if not quality_valid:
            risk_type = "DEVICE_QUALITY"
            return result("REVIEW_REQUIRED")
        if site["current_quantity"] < site["low_threshold"]:
            risk_type = "LOW_STOCK"
        elif site["current_quantity"] > site["high_threshold"]:
            risk_type = "OVERSTOCK"
        triggered = risk_type != "MONITORING"
        checks.append({"check": "THRESHOLD", "passed": True, "triggered": triggered, "risk_type": risk_type, "current_quantity": site["current_quantity"], "low_threshold": site["low_threshold"], "high_threshold": site["high_threshold"], "parameter_status": "PROPOSED"})
        if not triggered:
            return result("NORMAL")
        consecutive_rows = conn.execute("SELECT risk_type,occurred_at FROM risk_events WHERE site_id=? AND source_run_id=? ORDER BY rowid DESC LIMIT 50", (site_id, source_run_id)).fetchall()
        consecutive_times: list[str] = []
        for previous in consecutive_rows:
            if previous["risk_type"] != risk_type:
                break
            consecutive_times.append(previous["occurred_at"])
        occurrence = len(consecutive_times) + 1
        consecutive_passed = occurrence >= k
        checks.append({"check": "CONSECUTIVE", "passed": consecutive_passed, "observed": occurrence, "required": k, "parameter_status": "PROPOSED"})
        if not consecutive_passed:
            return result("WAITING_CONSECUTIVE")
        elapsed = _elapsed_seconds(consecutive_times[-1], now_dt) / 60 if consecutive_times else duration_minutes
        duration_passed = elapsed >= duration_minutes
        checks.append({"check": "DURATION", "passed": duration_passed, "observed_minutes": elapsed, "required_minutes": duration_minutes, "parameter_status": "PROPOSED"})
        if not duration_passed:
            return result("WAITING_DURATION")
        required_quantity = site["target_quantity"] - site["current_quantity"] if risk_type == "LOW_STOCK" else site["current_quantity"] - site["target_quantity"]
        minimum_passed = required_quantity >= minimum
        checks.append({"check": "MINIMUM_QUANTITY", "passed": minimum_passed, "required_quantity": required_quantity, "minimum": minimum, "unit": "辆", "parameter_status": "PROPOSED"})
        if not minimum_passed:
            return result("BELOW_MINIMUM")
        duplicate = conn.execute("SELECT * FROM suggestions WHERE site_id=? AND risk_type=? AND source_run_id=? AND status IN ('PENDING_REVIEW','APPROVED') ORDER BY created_at DESC LIMIT 1", (site_id, risk_type, source_run_id)).fetchone()
        checks.append({"check": "DEDUPLICATION", "passed": duplicate is None, "existing_suggestion_id": duplicate["id"] if duplicate else None})
        if duplicate is not None:
            return result("DUPLICATE", existing_suggestion_id=duplicate["id"])
        last_suggestion = conn.execute("SELECT created_at FROM suggestions WHERE site_id=? AND risk_type=? AND source_run_id=? ORDER BY rowid DESC LIMIT 1", (site_id, risk_type, source_run_id)).fetchone()
        cooling = last_suggestion is not None and _elapsed_seconds(last_suggestion["created_at"], now_dt) < cooldown_minutes * 60
        checks.append({"check": "COOLDOWN", "passed": not cooling, "cooldown_minutes": cooldown_minutes, "last_suggestion_at": last_suggestion["created_at"] if last_suggestion else None, "parameter_status": "PROPOSED"})
        if cooling:
            return result("COOLDOWN")
        if risk_type == "LOW_STOCK":
            route_rows = conn.execute("SELECT * FROM routes WHERE target_site_id=? ORDER BY travel_minutes", (site_id,)).fetchall()
        else:
            route_rows = conn.execute("SELECT * FROM routes WHERE source_site_id=? ORDER BY travel_minutes", (site_id,)).fetchall()
        candidates: list[dict[str, Any]] = []
        for route_row in route_rows:
            route = row_dict(route_row)
            source_id = route["source_site_id"]
            target_id = route["target_site_id"]
            source_site = row_dict(conn.execute("SELECT * FROM sites WHERE id=?", (source_id,)).fetchone())
            target_site = row_dict(conn.execute("SELECT * FROM sites WHERE id=?", (target_id,)).fetchone())
            source_available = source_site["current_quantity"] - source_site["safety_stock"]
            target_space = target_site["capacity"] - target_site["current_quantity"]
            quantity = max(0, min(required_quantity, source_available, target_space, route["personnel_capacity"], route["vehicle_capacity"], max_task)) if route["is_open"] else 0
            candidate = {
                "route_id": route["id"],
                "source_site_id": source_id,
                "target_site_id": target_id,
                "quantity": quantity,
                "required_quantity": required_quantity,
                "route_open": bool(route["is_open"]),
                "source_after": source_site["current_quantity"] - quantity,
                "source_safety_stock": source_site["safety_stock"],
                "target_after": target_site["current_quantity"] + quantity,
                "target_capacity": target_site["capacity"],
                "personnel_capacity": route["personnel_capacity"],
                "vehicle_capacity": route["vehicle_capacity"],
                "travel_minutes": route["travel_minutes"],
                "distance_km": route["distance_km"],
                "cost_value": route["cost_value"],
                "cost_unit": route["cost_unit"],
            }
            candidate["route_score"] = round(travel_weight * route["travel_minutes"] + distance_weight * route["distance_km"] + cost_weight * route["cost_value"], 4)
            candidate["constraints_passed"] = bool(route["is_open"] and quantity >= minimum and candidate["source_after"] >= source_site["safety_stock"] and candidate["target_after"] <= target_site["capacity"])
            candidates.append(candidate)
        candidate_passed = any(item["quantity"] > 0 for item in candidates)
        checks.append({"check": "CANDIDATE", "passed": candidate_passed, "evaluated_routes": len(candidates)})
        if not candidate_passed:
            return result("NO_CANDIDATE")
        feasible = [item for item in candidates if item["constraints_passed"]]
        feasible.sort(key=lambda item: (-item["quantity"], item["route_score"], item["route_id"]))
        selected = feasible[0] if feasible else None
        checks.append({"check": "RESOURCE_CONSTRAINTS", "passed": selected is not None, "hard_constraints": ["TARGET_CAPACITY", "SOURCE_SAFETY_STOCK", "ROUTE_OPEN", "PERSONNEL_CAPABILITY", "VEHICLE_CAPABILITY"], "candidates": candidates})
        if selected is None:
            return result("NO_FEASIBLE_RESOURCE")
        checks.append({"check": "MANUAL_REVIEW", "passed": True, "status": "PENDING_REVIEW", "auto_approve": False})
        suggestion_id = new_id("SUG")
        risk_id = new_id("RISK")
        valid_until = (now_dt + timedelta(minutes=valid_minutes)).isoformat(timespec="microseconds")
        input_snapshot = {"site": site, "required_quantity": required_quantity, "occurrence_count": occurrence, "forecast_policy": "预测仅作解释输入，不直接派单"}
        conn.execute(
            """INSERT INTO risk_events(id,site_id,risk_type,status,occurrence_count,suggestion_id,decision_snapshot_json,input_snapshot_json,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (risk_id, site_id, risk_type, "PROPOSED", occurrence, suggestion_id, json_text(checks), json_text(input_snapshot), now, source_run_id, source, get_settings().environment_kind, correlation_id, now),
        )
        reason = f"{risk_type} 连续 {occurrence} 次达到 PROPOSED 阈值；从 {selected['source_site_id']} 向 {selected['target_site_id']} 调拨 {selected['quantity']} 辆。调出来源验收前快照保留安全库存，目标不超容量，路线 {selected['route_id']} 开放且人员车辆能力满足，默认等待人工审核。"
        try:
            conn.execute(
                """INSERT INTO suggestions(id,risk_event_id,site_id,risk_type,source_site_id,target_site_id,route_id,quantity,status,reason,input_snapshot_json,constraints_json,parameter_version,parameter_status,valid_until,version,source_run_id,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (suggestion_id, risk_id, site_id, risk_type, selected["source_site_id"], selected["target_site_id"], selected["route_id"], selected["quantity"], "PENDING_REVIEW", reason, json_text(input_snapshot), json_text({"checks": checks, "selected": selected, "candidates": candidates}), parameters["dispatch.consecutive_k"]["version"], "PROPOSED", valid_until, 1, source_run_id, source, get_settings().environment_kind, correlation_id, now),
            )
        except sqlite3.IntegrityError as exc:
            raise AppError(409, "SUGGESTION_DUPLICATED", "同源风险已存在有效建议") from exc
        suggestion = with_suggestion_label(row_dict(conn.execute("SELECT * FROM suggestions WHERE id=?", (suggestion_id,)).fetchone()))
        risk = row_dict(conn.execute("SELECT * FROM risk_events WHERE id=?", (risk_id,)).fetchone())
        risk["decision_snapshot"] = json_value(risk.pop("decision_snapshot_json"), [])
        risk["input_snapshot"] = json_value(risk.pop("input_snapshot_json"), {})
        append_outbox(conn, "risk.evaluated", risk, source, correlation_id, source_run_id)
        append_outbox(conn, "suggestion.created", suggestion, source, correlation_id, source_run_id)
        append_audit(conn, actor, "CREATE", "SUGGESTION", suggestion_id, source_label=source, correlation_id=correlation_id, details={"risk_event_id": risk_id, "quantity": selected["quantity"], "manual_review_required": True, "parameter_status": "PROPOSED"})
        return {"status": "PROPOSED", "risk_event": risk, "evaluation": {"checks": checks, "occurrence_count": occurrence, "parameters": parameters}, "suggestion": suggestion, "workorder_created": False, "correlation_id": correlation_id}


def list_suggestions(status: str | None = None, source_label: str | None = None, limit: int = 200, focus_id: str | None = None) -> dict[str, Any]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if status:
        clauses.append("status=?")
        parameters.append(status)
    if source_label:
        clauses.append("source_label=?")
        parameters.append(source_label)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    parameters.extend([focus_id, limit])
    conn = connect()
    try:
        items = [with_suggestion_label(row_dict(row)) for row in conn.execute(f"SELECT * FROM suggestions {where} ORDER BY (id=?) DESC, created_at DESC,rowid DESC LIMIT ?", tuple(parameters)).fetchall()]
    finally:
        conn.close()
    return {"items": items, "count": len(items), "default_review_status": "PENDING_REVIEW", "correlation_id": current_correlation_id()}
