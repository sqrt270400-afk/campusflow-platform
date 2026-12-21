from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now
from .common import validate_source_write


def serialize_forecast(row: Any) -> dict[str, Any]:
    item = row_dict(row)
    item["input_snapshot"] = json_value(item.pop("input_snapshot_json"), {})
    item["quantity_unit"] = "辆"
    item["effectiveness_status"] = "NOT_VALIDATED"
    return item


def latest_forecast_items(conn: Any, site_id: str, environment: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT * FROM forecasts
        WHERE site_id=? AND environment_kind=? AND generated_at=(
            SELECT MAX(generated_at) FROM forecasts WHERE site_id=? AND environment_kind=?
        ) ORDER BY horizon_minutes, rowid""",
        (site_id, environment, site_id, environment),
    ).fetchall()
    return [serialize_forecast(row) for row in rows]


def read_forecasts(site_id: str) -> dict[str, Any]:
    conn = connect()
    try:
        if conn.execute("SELECT 1 FROM sites WHERE id=?", (site_id,)).fetchone() is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        items = latest_forecast_items(conn, site_id, get_settings().environment_kind)
        return {
            "site_id": site_id,
            "items": items,
            "windows_minutes": [5, 15, 30],
            "generated_at": items[0]["generated_at"] if items else None,
            "batch_correlation_id": items[0]["correlation_id"] if items else None,
            "baseline_version": items[0]["baseline_version"] if items else None,
            "evaluation_status": "NOT_VALIDATED" if items else "NOT_GENERATED",
            "inventory_changed": False,
        }
    finally:
        conn.close()


def forecast_history(site_id: str, horizon: int) -> dict[str, Any]:
    env = get_settings().environment_kind
    conn = connect()
    try:
        if conn.execute("SELECT 1 FROM sites WHERE id=? AND environment_kind=?", (site_id, env)).fetchone() is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        rows = conn.execute(
            """WITH latest AS (
                SELECT source_label,baseline_version FROM forecasts
                WHERE site_id=:site AND environment_kind=:env AND horizon_minutes=:horizon
                ORDER BY generated_at DESC, rowid DESC LIMIT 1
            ) SELECT f.* FROM forecasts f JOIN latest l USING (source_label,baseline_version)
            WHERE f.site_id=:site AND f.environment_kind=:env AND f.horizon_minutes=:horizon
            ORDER BY f.generated_at DESC, f.rowid DESC LIMIT 16""",
            {"site": site_id, "env": env, "horizon": horizon},
        ).fetchall()
    finally:
        conn.close()
    return {"items": [serialize_forecast(row) for row in reversed(rows)]}


def generate_forecasts(
    site_id: str,
    actor: dict[str, Any] | None = None,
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
        source = source_label or ("REPLAY" if site["source_label"] == "REPLAY" else "SIMULATED")
        validate_source_write(source)
        setting_rows = conn.execute("SELECT key,value_json FROM settings WHERE key IN ('forecast.recent_window_size','forecast.sensitivity','forecast.baseline_version') AND environment_kind=?", (get_settings().environment_kind,)).fetchall()
        configuration = {row["key"]: json_value(row["value_json"]) for row in setting_rows}
        recent_window = int(configuration.get("forecast.recent_window_size", 5))
        sensitivity = float(configuration.get("forecast.sensitivity", 1))
        baseline_version = str(configuration.get("forecast.baseline_version", "aggregate-rule-v1"))
        ledger_rows = conn.execute("SELECT delta FROM inventory_ledger WHERE site_id=? AND entry_type<>'SEED' ORDER BY rowid DESC LIMIT ?", (site_id, recent_window)).fetchall()
        recent_net = sum(row["delta"] for row in reversed(ledger_rows))
        generated = datetime.now(timezone.utc)
        results: list[dict[str, Any]] = []
        for horizon in (5, 15, 30):
            factor = horizon / 5
            schedule_wave = ((int(site_id[-2:]) + horizon // 5) % 3 - 1) if site_id[-2:].isdigit() else 0
            target_gap = site["target_quantity"] - site["current_quantity"]
            inflow = max(0, round(sensitivity * (max(0, target_gap) * 0.04 * factor + max(0.0, site["demand_bias"] + schedule_wave * 0.2) * factor + max(0, -recent_net) * 0.1)))
            outflow = max(0, round(sensitivity * (max(0, -target_gap) * 0.03 * factor + max(0.0, -site["demand_bias"] - schedule_wave * 0.2) * factor + max(0, recent_net) * 0.1)))
            projected = min(site["capacity"], max(0, site["current_quantity"] + inflow - outflow))
            target_at = (generated + timedelta(minutes=horizon)).isoformat(timespec="microseconds")
            snapshot = {
                "input_cutoff": generated.isoformat(timespec="microseconds"),
                "current_operational_quantity": site["current_quantity"],
                "recent_net_change": recent_net,
                "recent_window_size": recent_window,
                "sensitivity": sensitivity,
                "baseline_version": baseline_version,
                "aggregate_schedule": {"date_type": "WORKDAY", "privacy_level": "AGGREGATED", "schedule_wave": schedule_wave, "version": "demo-schedule-v1"},
                "aggregate_od": {"direction_bias": site["demand_bias"], "version": "demo-od-v1"},
                "site_capacity": site["capacity"],
            }
            quality = "SIMULATED_PROTOTYPE" if source == "SIMULATED" else "REPLAY_PROTOTYPE" if source == "REPLAY" else "RULE_BASELINE_UNVALIDATED"
            explanation = f"按 {horizon} 分钟独立窗口计算：目标缺口 {target_gap} 辆、最近 {recent_window} 条样本净变化 {recent_net} 辆、灵敏度 {sensitivity}、聚合课表波动 {schedule_wave}、OD 偏向 {site['demand_bias']}；净流入 {inflow} 辆，净流出 {outflow} 辆，推算库存限制在 0 至容量 {site['capacity']} 辆。结果为可解释原型基线，不代表真实运营效果。"
            forecast_id = new_id("FCT")
            now = utc_now()
            conn.execute(
                """INSERT INTO forecasts(id,site_id,horizon_minutes,predicted_inflow,predicted_outflow,projected_quantity,generated_at,target_at,input_snapshot_json,baseline_version,quality,explanation,source_run_id,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (forecast_id, site_id, horizon, inflow, outflow, projected, generated.isoformat(timespec="microseconds"), target_at, json_text(snapshot), baseline_version, quality, explanation, source_run_id, source, get_settings().environment_kind, correlation_id, now),
            )
            forecast = serialize_forecast(conn.execute("SELECT * FROM forecasts WHERE id=?", (forecast_id,)).fetchone())
            append_outbox(conn, "forecast.generated", forecast, source, correlation_id, source_run_id)
            results.append(forecast)
        append_audit(conn, actor, "GENERATE", "FORECAST_BATCH", site_id, source_label=source, correlation_id=correlation_id, details={"forecast_ids": [item["id"] for item in results], "generated_at": results[0]["generated_at"]})
    return {"site_id": site_id, "items": results, "windows_minutes": [5, 15, 30], "generated_at": results[0]["generated_at"], "baseline_version": baseline_version, "evaluation_status": "NOT_VALIDATED", "inventory_changed": False, "correlation_id": correlation_id}
