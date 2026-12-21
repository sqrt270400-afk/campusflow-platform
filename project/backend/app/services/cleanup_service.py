import hashlib
from typing import Any

from ..config import get_settings
from ..database import append_audit, transaction
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now


RUN_TABLES = (
    "inventory_corrections",
    "forecast_truth",
    "bus_assessments",
    "acceptances",

    "workorders",
    "suggestions",
    "risk_events",
    "forecasts",
    "observations",
    "inventory_ledger",
    "simulation_events",
    "outbox",
)


def _run(conn: Any, replay_run_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM replay_runs WHERE id=?", (replay_run_id,)).fetchone()
    if row is None:
        raise AppError(404, "REPLAY_RUN_NOT_FOUND", "回放运行不存在")
    run = row_dict(row)
    if run["status"] == "CLEANED":
        raise AppError(409, "REPLAY_ALREADY_CLEANED", "该回放已完成清理，不能重复删除工作数据")
    if run["status"] == "RUNNING":
        raise AppError(409, "REPLAY_STILL_RUNNING", "回放尚未结束，不能清理")
    return run


def _counts(conn: Any, replay_run_id: str) -> dict[str, int]:
    counts = {table: conn.execute(f"SELECT COUNT(*) AS value FROM {table} WHERE source_run_id=?", (replay_run_id,)).fetchone()["value"] for table in RUN_TABLES}
    counts["ai_calibrations"] = conn.execute("SELECT COUNT(*) AS value FROM ai_calibrations WHERE observation_id IN (SELECT id FROM observations WHERE source_run_id=?)", (replay_run_id,)).fetchone()["value"]
    counts["submissions"] = conn.execute("SELECT COUNT(*) AS value FROM submissions WHERE workorder_id IN (SELECT id FROM workorders WHERE source_run_id=?)", (replay_run_id,)).fetchone()["value"]
    counts["submission_attachments"] = conn.execute(
        """SELECT COUNT(*) AS value FROM submission_attachments a
        JOIN submissions s ON s.id=a.submission_id JOIN workorders w ON w.id=s.workorder_id
        WHERE w.source_run_id=?""", (replay_run_id,),
    ).fetchone()["value"]
    counts["workorder_revisions"] = conn.execute("SELECT COUNT(*) AS value FROM workorder_revisions WHERE workorder_id IN (SELECT id FROM workorders WHERE source_run_id=?)", (replay_run_id,)).fetchone()["value"]
    counts["workorder_history"] = conn.execute("SELECT COUNT(*) AS value FROM workorder_history WHERE workorder_id IN (SELECT id FROM workorders WHERE source_run_id=?)", (replay_run_id,)).fetchone()["value"]
    return counts


def _plan(conn: Any, run: dict[str, Any]) -> dict[str, Any]:
    counts = _counts(conn, run["id"])
    retained_audit_count = conn.execute("SELECT COUNT(*) AS value FROM audit_logs").fetchone()["value"]
    later_changes = 0
    if run["completed_at"]:
        later_changes = conn.execute("SELECT COUNT(*) AS value FROM inventory_ledger WHERE created_at>? AND source_run_id<>?", (run["completed_at"], run["id"])).fetchone()["value"]
    return {
        "replay_run_id": run["id"],
        "case_id": run["case_id"],
        "source_label": "REPLAY",
        "environment_kind": get_settings().environment_kind,
        "will_delete": counts,
        "will_restore": {"site_snapshot": True, "route_snapshot": True},
        "will_retain": {"audit_logs": retained_audit_count, "simulation_cases": True, "replay_run_metadata": True, "cleanup_record": True},
        "stop_consumption": {"background_workers": False, "close_realtime_connections": True},
        "production_pollution_check": {"prod_write_enabled": False, "transaction_environment": get_settings().environment_kind, "cross_domain_sync": False},
        "later_inventory_changes": later_changes,
    }


def preview_cleanup(replay_run_id: str) -> dict[str, Any]:
    with transaction() as conn:
        run = _run(conn, replay_run_id)
        plan = _plan(conn, run)
    return {"plan": plan, "confirmation_required": True, "executed": False, "correlation_id": current_correlation_id()}


def execute_cleanup(replay_run_id: str, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    if get_settings().environment_kind not in {"DEV", "TEST"}:
        raise AppError(403, "SIMULATION_PROD_FORBIDDEN", "PROD 不允许回放清理写操作")
    with transaction() as conn:
        run = _run(conn, replay_run_id)
        plan = _plan(conn, run)
        if plan["later_inventory_changes"]:
            raise AppError(409, "CLEANUP_STALE_SNAPSHOT", "回放后存在其他库存变化，为避免覆盖后续业务，已阻止快照恢复", {"later_inventory_changes": plan["later_inventory_changes"]})
        checksum = hashlib.sha256(json_text({"plan": plan, "site_snapshot": json_value(run["site_snapshot_json"], []), "route_snapshot": json_value(run["route_snapshot_json"], [])}).encode("utf-8")).hexdigest()
        deleted = plan["will_delete"]
        run_id = run["id"]
        conn.execute("DELETE FROM inventory_corrections WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM forecast_truth WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM bus_assessments WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM ai_calibrations WHERE observation_id IN (SELECT id FROM observations WHERE source_run_id=?)", (run_id,))
        conn.execute("DELETE FROM workorder_revisions WHERE workorder_id IN (SELECT id FROM workorders WHERE source_run_id=?)", (run_id,))
        conn.execute("DELETE FROM workorder_history WHERE workorder_id IN (SELECT id FROM workorders WHERE source_run_id=?)", (run_id,))
        conn.execute("DELETE FROM acceptances WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM submissions WHERE workorder_id IN (SELECT id FROM workorders WHERE source_run_id=?)", (run_id,))
        conn.execute("DELETE FROM workorders WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM suggestions WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM risk_events WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM forecasts WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM observations WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM inventory_ledger WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM simulation_events WHERE source_run_id=?", (run_id,))
        conn.execute("DELETE FROM outbox WHERE source_run_id=?", (run_id,))
        for site in json_value(run["site_snapshot_json"], []):
            conn.execute(
                "UPDATE sites SET current_quantity=?,quality_status=?,last_valid_at=?,version=?,source_label=?,correlation_id=? WHERE id=?",
                (site["current_quantity"], site["quality_status"], site["last_valid_at"], site["version"], site["source_label"], site["correlation_id"], site["id"]),
            )
        for route in json_value(run["route_snapshot_json"], []):
            conn.execute(
                "UPDATE routes SET is_open=?,version=?,source_label=?,correlation_id=? WHERE id=?",
                (route["is_open"], route["version"], route["source_label"], route["correlation_id"], route["id"]),
            )
        cleanup_id = new_id("CLEAN")
        now = utc_now()
        conn.execute(
            """INSERT INTO cleanup_records(id,replay_run_id,plan_json,deleted_counts_json,retained_audit_count,evidence_checksum,actor_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (cleanup_id, run_id, json_text(plan), json_text(deleted), plan["will_retain"]["audit_logs"], checksum, actor["id"], "REPLAY", get_settings().environment_kind, correlation_id, now),
        )
        conn.execute("UPDATE replay_runs SET status='CLEANED' WHERE id=?", (run_id,))
        append_audit(conn, actor, "REPLAY_CLEANUP", "REPLAY_RUN", run_id, source_label="REPLAY", correlation_id=correlation_id, previous_state=run["status"], details={"cleanup_id": cleanup_id, "evidence_checksum": checksum, "deleted_counts": deleted, "production_pollution_check": plan["production_pollution_check"]})
    return {"cleanup_id": cleanup_id, "plan": plan, "deleted_counts": deleted, "evidence_checksum": checksum, "executed": True, "correlation_id": correlation_id}
