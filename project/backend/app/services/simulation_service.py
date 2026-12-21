from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..schemas import SimulationEventRequest
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now
from .bus_service import create_bus_assessment
from .common import validate_source_write
from .dispatch_service import evaluate_dispatch
from .forecast_service import generate_forecasts
from .inventory_service import change_inventory


def list_cases() -> dict[str, Any]:
    conn = connect()
    try:
        items = [row_dict(row) for row in conn.execute("SELECT * FROM simulation_cases ORDER BY id").fetchall()]
    finally:
        conn.close()
    for item in items:
        item["events"] = json_value(item.pop("events_json"), [])
        item["expected_assertions"] = json_value(item.pop("expected_assertions_json"), [])
    return {"items": items, "count": len(items), "correlation_id": current_correlation_id()}


def process_event(
    payload: SimulationEventRequest,
    actor: dict[str, Any],
    source_label: str = "SIMULATED",
    case_id: str | None = None,
    source_run_id: str = "simulation",
    correlation_id: str | None = None,
    sequence_no: int = 1,
) -> dict[str, Any]:
    correlation_id = correlation_id or current_correlation_id()
    validate_source_write(source_label)
    event_id = new_id("SIM")
    now = utc_now()
    preliminary: dict[str, Any] = {"applied": True, "event_id": event_id}
    with transaction() as conn:
        if payload.event_type in {"INVENTORY_DELTA", "INVENTORY_SET", "CLASS_TIDE"}:
            if not payload.site_id:
                raise AppError(422, "SITE_REQUIRED", "库存或课表潮汐事件必须指定站点")
            if payload.event_type == "INVENTORY_SET":
                if payload.quantity is None:
                    raise AppError(422, "QUANTITY_REQUIRED", "库存设置事件必须提供 quantity")
                entry = change_inventory(conn, payload.site_id, actor, "SIMULATION_SET" if source_label == "SIMULATED" else "REPLAY_SET", event_id, "SIMULATION_INPUT", "仿真或回放库存设置", source_label, correlation_id, source_run_id, new_quantity=payload.quantity)
            else:
                delta = payload.delta if payload.delta is not None else 0
                entry = change_inventory(conn, payload.site_id, actor, "SIMULATION_DELTA" if source_label == "SIMULATED" else "REPLAY_DELTA", event_id, "SIMULATION_INPUT", "仿真或回放库存变化", source_label, correlation_id, source_run_id, delta=delta)
            preliminary["inventory_ledger"] = entry
        elif payload.event_type == "DEVICE_QUALITY":
            if not payload.site_id or payload.quality_status is None:
                raise AppError(422, "QUALITY_REQUIRED", "设备事件必须指定站点和质量状态")
            site = conn.execute("SELECT * FROM sites WHERE id=?", (payload.site_id,)).fetchone()
            if site is None:
                raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
            conn.execute("UPDATE sites SET quality_status=?,correlation_id=? WHERE id=?", (payload.quality_status.value, correlation_id, payload.site_id))
            risk_id = new_id("RISK")
            conn.execute(
                """INSERT INTO risk_events(id,site_id,risk_type,status,occurrence_count,suggestion_id,decision_snapshot_json,input_snapshot_json,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (risk_id, payload.site_id, "DEVICE_QUALITY", "REVIEW_REQUIRED", 1, None, json_text([{"check": "QUALITY", "passed": False, "quality_status": payload.quality_status.value}, {"check": "AUTO_DISPATCH", "passed": False}]), json_text({"last_valid_inventory": site["current_quantity"], "last_valid_at": site["last_valid_at"]}), now, source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
            )
            preliminary.update({"risk_event_id": risk_id, "inventory_changed": False, "last_valid_inventory": site["current_quantity"]})
        elif payload.event_type == "ROUTE_STATUS":
            if not payload.route_id or payload.is_open is None:
                raise AppError(422, "ROUTE_REQUIRED", "道路事件必须指定路线和开放状态")
            route = conn.execute("SELECT * FROM routes WHERE id=?", (payload.route_id,)).fetchone()
            if route is None:
                raise AppError(404, "ROUTE_NOT_FOUND", "路线不存在")
            conn.execute("UPDATE routes SET is_open=?,version=version+1,source_label=?,correlation_id=? WHERE id=?", (1 if payload.is_open else 0, source_label, correlation_id, payload.route_id))
            expired: list[str] = []
            if not payload.is_open:
                rows = conn.execute("SELECT id FROM suggestions WHERE route_id=? AND status='PENDING_REVIEW'", (payload.route_id,)).fetchall()
                expired = [row["id"] for row in rows]
                conn.execute("UPDATE suggestions SET status='EXPIRED',correlation_id=? WHERE route_id=? AND status='PENDING_REVIEW'", (correlation_id, payload.route_id))
            preliminary.update({"route_id": payload.route_id, "is_open": payload.is_open, "expired_suggestion_ids": expired, "inventory_changed": False})
        elif payload.event_type == "BUS_DEMAND":
            site_id = payload.site_id or "SITE-08"
            bus_result = create_bus_assessment(conn, site_id, payload.payload, actor, source_label, source_run_id, correlation_id)
            preliminary.update(bus_result)
            preliminary.update({"independent_bus_input": True, "real_plan_modified": False, "inventory_changed": False})
        elif payload.event_type != "EVALUATE":
            raise AppError(422, "SIMULATION_EVENT_INVALID", "不支持的仿真事件类型")
        if payload.event_type == "EVALUATE" and not payload.site_id:
            raise AppError(422, "SITE_REQUIRED", "评估事件必须指定站点")
        raw_payload = payload.model_dump(mode="json")
        conn.execute(
            """INSERT INTO simulation_events(id,case_id,event_type,site_id,route_id,payload_json,result_json,sequence_no,source_run_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (event_id, case_id, payload.event_type, payload.site_id, payload.route_id, json_text(raw_payload), json_text(preliminary), sequence_no, source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
        )
        append_audit(conn, actor, "SIMULATION_EVENT" if source_label == "SIMULATED" else "REPLAY_EVENT", "SIMULATION_EVENT", event_id, source_label=source_label, correlation_id=correlation_id, details={"event_type": payload.event_type, "source_run_id": source_run_id, "sequence_no": sequence_no})
        append_outbox(conn, "simulation.event", {"id": event_id, "event_type": payload.event_type, "site_id": payload.site_id, "route_id": payload.route_id, "payload": raw_payload, "result": preliminary, "source_run_id": source_run_id}, source_label, correlation_id, source_run_id)
    forecasts: dict[str, Any] | None = None
    evaluation: dict[str, Any] | None = None
    if payload.event_type in {"INVENTORY_DELTA", "INVENTORY_SET", "CLASS_TIDE"} and payload.site_id:
        forecasts = generate_forecasts(payload.site_id, actor, source_label, source_run_id, correlation_id)
    if payload.event_type in {"INVENTORY_DELTA", "INVENTORY_SET", "CLASS_TIDE", "EVALUATE"} and payload.site_id:
        evaluation = evaluate_dispatch(payload.site_id, actor, source_label, source_run_id, correlation_id)
    final_result = dict(preliminary)
    final_result["forecasts"] = forecasts
    final_result["evaluation"] = evaluation
    with transaction() as conn:
        conn.execute("UPDATE simulation_events SET result_json=? WHERE id=?", (json_text(final_result), event_id))
        append_outbox(conn, "simulation.completed", {"id": event_id, "result": final_result, "source_run_id": source_run_id}, source_label, correlation_id, source_run_id)
        event = row_dict(conn.execute("SELECT * FROM simulation_events WHERE id=?", (event_id,)).fetchone())
    event["payload"] = json_value(event.pop("payload_json"), {})
    event["result"] = json_value(event.pop("result_json"), {})
    return {"event": event, "evaluation": evaluation, "forecasts": forecasts, "source_label": source_label, "source_run_id": source_run_id, "correlation_id": correlation_id}


def replay_case(case_id: str, speed: float, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    validate_source_write("REPLAY")
    conn = connect()
    try:
        case_row = conn.execute("SELECT * FROM simulation_cases WHERE id=?", (case_id,)).fetchone()
    finally:
        conn.close()
    if case_row is None:
        raise AppError(404, "REPLAY_CASE_NOT_FOUND", "回放案例不存在")
    case = row_dict(case_row)
    events = json_value(case["events_json"], [])
    run_id = new_id("RPLRUN")
    with transaction() as conn:
        site_snapshot = [row_dict(row) for row in conn.execute("SELECT * FROM sites ORDER BY id").fetchall()]
        route_snapshot = [row_dict(row) for row in conn.execute("SELECT * FROM routes ORDER BY id").fetchall()]
        conn.execute(
            """INSERT INTO replay_runs(id,case_id,status,site_snapshot_json,route_snapshot_json,speed,random_seed,rules_version,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, case_id, "RUNNING", json_text(site_snapshot), json_text(route_snapshot), speed, case["random_seed"], case["rules_version"], "REPLAY", get_settings().environment_kind, correlation_id, utc_now()),
        )
    results: list[dict[str, Any]] = []
    try:
        for sequence_no, raw_event in enumerate(events, start=1):
            payload = SimulationEventRequest.model_validate(raw_event)
            results.append(process_event(payload, actor, "REPLAY", case_id, run_id, correlation_id, sequence_no))
    except Exception:
        with transaction() as conn:
            conn.execute("UPDATE replay_runs SET status='FAILED',completed_at=? WHERE id=?", (utc_now(), run_id))
        raise
    with transaction() as conn:
        completed_at = utc_now()
        conn.execute("UPDATE replay_runs SET status='COMPLETED',completed_at=? WHERE id=?", (completed_at, run_id))
        derivative_counts: dict[str, int] = {}
        for table in ("inventory_ledger", "observations", "forecasts", "risk_events", "suggestions", "workorders", "acceptances", "simulation_events"):
            derivative_counts[table] = conn.execute(f"SELECT COUNT(*) AS value FROM {table} WHERE source_run_id=?", (run_id,)).fetchone()["value"]
        inventory_effects = {
            row["site_id"]: row["delta"]
            for row in conn.execute("SELECT site_id,SUM(delta) AS delta FROM inventory_ledger WHERE source_run_id=? GROUP BY site_id ORDER BY site_id", (run_id,)).fetchall()
        }
        suggestions = [
            {
                "risk_type": item["evaluation"]["suggestion"]["risk_type"],
                "source_site_id": item["evaluation"]["suggestion"]["source_site_id"],
                "target_site_id": item["evaluation"]["suggestion"]["target_site_id"],
                "route_id": item["evaluation"]["suggestion"]["route_id"],
                "quantity": item["evaluation"]["suggestion"]["quantity"],
                "status": item["evaluation"]["suggestion"]["status"],
                "source_label": item["evaluation"]["suggestion"]["source_label"],
            }
            for item in results
            if item.get("evaluation") and item["evaluation"].get("suggestion")
        ]
        actual_order = [item["event"]["event_type"] for item in results]
        expected_order = [item["event_type"] for item in events]
        semantic = {
            "event_order": actual_order,
            "evaluation_statuses": [item["evaluation"]["status"] for item in results if item.get("evaluation")],
            "suggestions": suggestions,
            "inventory_effects": inventory_effects,
            "source_label": "REPLAY",
        }
        assertion_results = [
            {"assertion": "事件顺序固定", "passed": actual_order == expected_order},
            {"assertion": "派生物来源为REPLAY", "passed": all(item["source_label"] == "REPLAY" for item in results)},
            {"assertion": "最多生成一个有效建议", "passed": len(suggestions) <= 1},
        ]
        append_audit(conn, actor, "REPLAY_COMPLETE", "SIMULATION_CASE", case_id, source_label="REPLAY", correlation_id=correlation_id, details={"replay_run_id": run_id, "speed": speed, "random_seed": case["random_seed"], "rules_version": case["rules_version"], "derivative_counts": derivative_counts, "assertion_results": assertion_results})
    return {"replay_run_id": run_id, "case": {"id": case["id"], "name": case["name"], "rules_version": case["rules_version"], "random_seed": case["random_seed"], "original_source_label": case["source_label"], "expected_assertions": json_value(case["expected_assertions_json"], [])}, "speed": speed, "events": results, "derivative_counts": derivative_counts, "semantic_summary": semantic, "assertion_results": assertion_results, "source_label": "REPLAY", "real_external_calls": False, "correlation_id": correlation_id}