from typing import Any

from ..config import get_settings
from ..database import connect
from ..utils import current_correlation_id, utc_now


def reports(actor: dict[str, Any], source_label: str | None = None) -> dict[str, Any]:
    conn = connect()
    try:
        sources = [source_label] if source_label else ["REAL", "SIMULATED", "REPLAY"]
        groups: list[dict[str, Any]] = []
        for source in sources:
            counts: dict[str, int] = {}
            for table in ("observations", "ai_calibrations", "inventory_ledger", "forecasts", "risk_events", "suggestions", "submissions", "acceptances", "simulation_events"):
                counts[table] = conn.execute(f"SELECT COUNT(*) AS value FROM {table} WHERE source_label=? AND environment_kind=?", (source, get_settings().environment_kind)).fetchone()["value"]
            if actor["role"] == "OPS":
                counts["workorders"] = conn.execute("SELECT COUNT(*) AS value FROM workorders WHERE source_label=? AND environment_kind=? AND assigned_to=?", (source, get_settings().environment_kind, actor["id"])).fetchone()["value"]
                status_rows = conn.execute("SELECT status,COUNT(*) AS value FROM workorders WHERE source_label=? AND environment_kind=? AND assigned_to=? GROUP BY status", (source, get_settings().environment_kind, actor["id"])).fetchall()
            else:
                counts["workorders"] = conn.execute("SELECT COUNT(*) AS value FROM workorders WHERE source_label=? AND environment_kind=?", (source, get_settings().environment_kind)).fetchone()["value"]
                status_rows = conn.execute("SELECT status,COUNT(*) AS value FROM workorders WHERE source_label=? AND environment_kind=? GROUP BY status", (source, get_settings().environment_kind)).fetchall()
            current_inventory = conn.execute("SELECT COALESCE(SUM(current_quantity),0) AS value FROM sites WHERE source_label=? AND environment_kind=?", (source, get_settings().environment_kind)).fetchone()["value"]
            groups.append({"source_label": source, "environment_kind": get_settings().environment_kind, "record_counts": counts, "current_inventory_quantity": current_inventory, "quantity_unit": "辆", "workorder_status_counts": {row["status"]: row["value"] for row in status_rows}, "real_effectiveness_claim": False})
    finally:
        conn.close()
    return {"groups": groups, "grouped_by": "source_label", "mixed_source_grand_total": None, "default_environment_filter": get_settings().environment_kind, "generated_at": utc_now(), "correlation_id": current_correlation_id()}


def operations(actor: dict[str, Any], active_connections: int = 0) -> dict[str, Any]:
    conn = connect()
    try:
        if actor["role"] == "OPS":
            pending_tasks = conn.execute("SELECT (SELECT COUNT(*) FROM suggestions WHERE status='PENDING_REVIEW')+(SELECT COUNT(*) FROM workorders WHERE status NOT IN ('COMPLETED','CANCELLED','REJECTED') AND assigned_to=?) AS value", (actor["id"],)).fetchone()["value"]
        else:
            pending_tasks = conn.execute("SELECT (SELECT COUNT(*) FROM suggestions WHERE status='PENDING_REVIEW')+(SELECT COUNT(*) FROM workorders WHERE status NOT IN ('COMPLETED','CANCELLED','REJECTED')) AS value").fetchone()["value"]
        capture_failures = conn.execute("SELECT COUNT(*) AS value FROM observations WHERE quality_status IN ('OFFLINE','NO_FRAME')").fetchone()["value"]
        low_confidence = conn.execute("SELECT COUNT(*) AS value FROM observations WHERE quality_status='LOW_CONFIDENCE' OR confidence<0.5").fetchone()["value"]
        forecast_failures = conn.execute("SELECT COUNT(*) AS value FROM forecasts WHERE quality='UNAVAILABLE'").fetchone()["value"]
        workorder_failures = conn.execute("SELECT COUNT(*) AS value FROM audit_logs WHERE action='APPROVE' AND result IN ('DENIED','FAILURE')").fetchone()["value"]
    finally:
        conn.close()
    now = utc_now()
    correlation_id = current_correlation_id()

    def metric(code: str, name: str, value: Any, unit: str, measurement_status: str = "MEASURED", status: str = "RECORDED") -> dict[str, Any]:
        return {"code": code, "name": name, "status": status if measurement_status == "MEASURED" else "NOT_MEASURED", "measurement_status": measurement_status, "value": value if measurement_status == "MEASURED" else None, "unit": unit, "threshold_status": "PENDING_APPROVAL", "source_label": "REAL", "environment_kind": get_settings().environment_kind, "correlation_id": correlation_id, "last_measured_at": now if measurement_status == "MEASURED" else None}

    metrics = [
        metric("MON-01", "接口可用性", 1, "布尔", status="UP"),
        metric("MON-02", "任务积压", pending_tasks, "项"),
        metric("MON-03", "摄像头在线", None, "比例", "NOT_MEASURED"),
        metric("MON-04", "抓拍失败", capture_failures, "次"),
        metric("MON-05", "识别耗时", None, "毫秒", "NOT_MEASURED"),
        metric("MON-06", "低置信度", low_confidence, "次"),
        metric("MON-07", "预测失败", forecast_failures, "次"),
        metric("MON-08", "工单创建失败", workorder_failures, "次"),
        metric("MON-09", "实时连接", active_connections, "个", status="CONNECTED" if active_connections else "NO_ACTIVE_CONNECTION"),
    ]
    return {"items": metrics, "metric_count": 9, "sla_status": "NOT_MEASURED", "proposed_latency_baselines_seconds": {"recognition": 3, "display": 3, "simulation_push": 2}, "degradation": {"camera": "人工/模拟/回放观测，不修改最后有效库存", "forecast": "可解释基线或明确不可用", "websocket": "只读快照或轮询"}, "generated_at": now, "correlation_id": correlation_id}