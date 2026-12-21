from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..schemas import InventoryCalibrationRequest, InventoryCorrectionRequest
from ..utils import AppError, current_correlation_id, new_id, row_dict, utc_now
from .common import validate_source_write


def change_inventory(
    conn: Any,
    site_id: str,
    actor: dict[str, Any],
    entry_type: str,
    reference_id: str,
    reason_code: str,
    reason: str,
    source_label: str,
    correlation_id: str,
    source_run_id: str = "default",
    new_quantity: int | None = None,
    delta: int | None = None,
) -> dict[str, Any]:
    validate_source_write(source_label)
    if (new_quantity is None) == (delta is None):
        raise AppError(422, "INVENTORY_CHANGE_INVALID", "库存变更必须且只能指定新值或差值")
    site = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    if site is None:
        raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
    before = site["current_quantity"]
    after = new_quantity if new_quantity is not None else before + int(delta)
    if after < 0:
        raise AppError(409, "INVENTORY_NEGATIVE_FORBIDDEN", "库存不能为负", {"site_id": site_id, "before": before, "requested_after": after})
    if after > site["capacity"]:
        raise AppError(409, "INVENTORY_CAPACITY_EXCEEDED", "库存不能超过站点容量", {"site_id": site_id, "capacity": site["capacity"], "requested_after": after})
    now = utc_now()
    ledger_id = new_id("LED")
    conn.execute(
        """INSERT INTO inventory_ledger(id,site_id,entry_type,reference_id,before_quantity,after_quantity,delta,reason_code,reason,actor_id,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (ledger_id, site_id, entry_type, reference_id, before, after, after - before, reason_code, reason, actor.get("id"), now, source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
    )
    conn.execute(
        "UPDATE sites SET current_quantity=?,last_valid_at=?,source_label=?,correlation_id=? WHERE id=?",
        (after, now, source_label, correlation_id, site_id),
    )
    entry = row_dict(conn.execute("SELECT * FROM inventory_ledger WHERE id=?", (ledger_id,)).fetchone())
    append_outbox(conn, "inventory.changed", {"ledger": entry, "site_id": site_id, "before_quantity": before, "after_quantity": after}, source_label, correlation_id, source_run_id)
    return entry


def list_ledger(site_id: str | None = None, source_label: str | None = None, limit: int = 200) -> dict[str, Any]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if site_id:
        clauses.append("site_id=?")
        parameters.append(site_id)
    if source_label:
        clauses.append("source_label=?")
        parameters.append(source_label)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    parameters.append(limit)
    conn = connect()
    try:
        items = [row_dict(row) for row in conn.execute(f"SELECT * FROM inventory_ledger {where} ORDER BY created_at DESC,rowid DESC LIMIT ?", tuple(parameters)).fetchall()]
    finally:
        conn.close()
    for item in items:
        item["quantity_unit"] = "辆"
    return {"items": items, "count": len(items), "correlation_id": current_correlation_id()}


def site_inventory_history(site_id: str, start_date: date, end_date: date, actor: dict[str, Any]) -> dict[str, Any]:
    if not 0 <= (end_date - start_date).days < 90 or start_date == date.min or end_date == date.max:
        raise AppError(422, "HISTORY_DATE_RANGE_INVALID", "请选择有效的日期范围，最多 90 天")
    campus_timezone = timezone(timedelta(hours=8))
    lower = datetime.combine(start_date, time.min, campus_timezone).astimezone(timezone.utc).isoformat(timespec="microseconds")
    upper = datetime.combine(end_date + timedelta(days=1), time.min, campus_timezone).astimezone(timezone.utc).isoformat(timespec="microseconds")
    environment = get_settings().environment_kind
    limit = 200
    conn = connect()
    try:
        if conn.execute("SELECT 1 FROM sites WHERE id=? AND environment_kind=?", (site_id, environment)).fetchone() is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        rows = conn.execute(
            """SELECT l.id, l.occurred_at, l.entry_type, l.source_label, l.before_quantity, l.after_quantity, l.delta,
                      CASE WHEN :has_detail THEN l.reason END AS reason,
                      CASE WHEN :has_detail THEN COALESCE(a.workorder_id, c.workorder_id) END AS workorder_id
            FROM inventory_ledger l
            LEFT JOIN acceptances a ON l.entry_type='TRANSFER_ACCEPTANCE' AND a.id=l.reference_id
                AND a.environment_kind=l.environment_kind
            LEFT JOIN inventory_corrections c ON c.ledger_id=l.id AND c.environment_kind=l.environment_kind
            WHERE l.site_id=:site_id AND l.environment_kind=:environment
              AND l.occurred_at>=:lower AND l.occurred_at<:upper
            ORDER BY l.occurred_at DESC,l.rowid DESC LIMIT :limit""",
            {"site_id": site_id, "environment": environment, "lower": lower, "upper": upper, "limit": limit + 1,
             "has_detail": actor["role"] in {"DISP", "ACC"}},
        ).fetchall()
    finally:
        conn.close()
    return {"items": [row_dict(row) for row in reversed(rows[:limit])], "truncated": len(rows) > limit}


def calibrate_inventory(payload: InventoryCalibrationRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    validate_source_write(payload.source_label.value)
    reference_id = new_id("INVCAL")
    with transaction() as conn:
        if payload.expected_quantity is not None:
            current = conn.execute("SELECT current_quantity FROM sites WHERE id=? AND environment_kind=?", (payload.site_id, get_settings().environment_kind)).fetchone()
            if current is None:
                raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
            if current["current_quantity"] != payload.expected_quantity:
                raise AppError(409, "INVENTORY_STALE", "库存已变化，请刷新后重新核对")
        entry = change_inventory(
            conn,
            payload.site_id,
            actor,
            "BUSINESS_CALIBRATION",
            reference_id,
            payload.reason_code,
            payload.reason,
            payload.source_label.value,
            correlation_id,
            new_quantity=payload.new_quantity,
        )
        append_audit(
            conn,
            actor,
            "BUSINESS_CALIBRATE",
            "INVENTORY",
            reference_id,
            reason=payload.reason,
            source_label=payload.source_label.value,
            correlation_id=correlation_id,
            previous_state=str(entry["before_quantity"]),
            details={"reason_code": payload.reason_code, "after_quantity": entry["after_quantity"]},
        )
        site = row_dict(conn.execute("SELECT * FROM sites WHERE id=?", (payload.site_id,)).fetchone())
    return {"calibration_id": reference_id, "ledger": entry, "site": site, "ai_observation_changed": False, "correlation_id": correlation_id}

def create_correction(workorder_id: str, payload: InventoryCorrectionRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = conn.execute("SELECT * FROM workorders WHERE id=?", (workorder_id,)).fetchone()
        if workorder is None:
            raise AppError(404, "WORKORDER_NOT_FOUND", "原工单不存在")
        if workorder["status"] != "COMPLETED" or workorder["workorder_type"] != "BIKE_TRANSFER":
            raise AppError(409, "CORRECTION_STATE_FORBIDDEN", "只有已完成单车调拨工单可以发起关联库存更正")
        acceptance = conn.execute("SELECT * FROM acceptances WHERE workorder_id=? AND decision='APPROVE' ORDER BY rowid DESC LIMIT 1", (workorder_id,)).fetchone()
        if acceptance is None:
            raise AppError(409, "ORIGINAL_ACCEPTANCE_REQUIRED", "原工单缺少有效验收事件")
        if payload.site_id not in {workorder["source_site_id"], workorder["target_site_id"]}:
            raise AppError(422, "CORRECTION_SITE_INVALID", "更正站点必须属于原调拨工单")
        correction_key = payload.correction_key or new_id("CORRECTKEY")
        existing = conn.execute("SELECT * FROM inventory_corrections WHERE correction_key=?", (correction_key,)).fetchone()
        if existing is not None:
            append_audit(conn, actor, "INVENTORY_CORRECTION", "WORKORDER", workorder_id, result="ALREADY_PROCESSED", reason=payload.reason, source_label=workorder["source_label"], correlation_id=correlation_id, details={"correction_id": existing["id"], "inventory_changed": False})
            return {"correction": row_dict(existing), "already_processed": True, "inventory_changed": False, "workorder_reopened": False, "correlation_id": correlation_id}
        correction_id = new_id("CORRECT")
        entry = change_inventory(
            conn,
            payload.site_id,
            actor,
            "POST_ACCEPTANCE_CORRECTION",
            correction_id,
            payload.reason_code,
            payload.reason,
            workorder["source_label"],
            correlation_id,
            (workorder["source_run_id"] or "default"),
            new_quantity=payload.new_quantity,
        )
        conn.execute(
            """INSERT INTO inventory_corrections(id,correction_key,workorder_id,acceptance_id,site_id,ledger_id,reason_code,reason,actor_id,source_run_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (correction_id, correction_key, workorder_id, acceptance["id"], payload.site_id, entry["id"], payload.reason_code, payload.reason, actor["id"], (workorder["source_run_id"] or "default"), workorder["source_label"], get_settings().environment_kind, correlation_id, utc_now()),
        )
        append_audit(conn, actor, "INVENTORY_CORRECTION", "WORKORDER", workorder_id, reason=payload.reason, source_label=workorder["source_label"], correlation_id=correlation_id, previous_state=str(entry["before_quantity"]), details={"correction_id": correction_id, "original_acceptance_id": acceptance["id"], "original_ledger_reference": acceptance["id"], "after_quantity": entry["after_quantity"], "workorder_reopened": False})
        correction = row_dict(conn.execute("SELECT * FROM inventory_corrections WHERE id=?", (correction_id,)).fetchone())
    return {"correction": correction, "ledger": entry, "already_processed": False, "inventory_changed": True, "workorder_reopened": False, "original_acceptance_replayed": False, "correlation_id": correlation_id}
