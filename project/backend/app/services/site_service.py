from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..schemas import SiteCreateRequest, SiteParametersRequest
from ..utils import AppError, current_correlation_id, json_value, new_id, row_dict, utc_now
from .common import STATUS_LABELS, validate_source_write, with_status_label, with_suggestion_label
from .forecast_service import latest_forecast_items


def serialize_site(row: Any) -> dict[str, Any]:
    site = row_dict(row)
    site["operational_quantity"] = site["current_quantity"]
    site["quantity_unit"] = "辆"
    site["coordinate_kind"] = "SIMULATED_CAMPUS_MAP"
    return site


def list_sites() -> dict[str, Any]:
    conn = connect()
    try:
        sites = [serialize_site(row) for row in conn.execute("SELECT * FROM sites ORDER BY id").fetchall()]
        routes = [row_dict(row) for row in conn.execute("SELECT * FROM routes ORDER BY id").fetchall()]
    finally:
        conn.close()
    return {
        "items": sites,
        "routes": routes,
        "map": {"kind": "OFFLINE_SIMULATED_CAMPUS", "width": 1000, "height": 600, "real_gis_integrated": False},
        "environment_kind": get_settings().environment_kind,
        "correlation_id": current_correlation_id(),
    }


def create_site(payload: SiteCreateRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    validate_source_write(payload.source_label.value)
    low = payload.low_threshold if payload.low_threshold is not None else max(payload.safety_stock, payload.target_quantity // 2)
    high = payload.high_threshold if payload.high_threshold is not None else min(payload.capacity, max(payload.target_quantity, payload.target_quantity + (payload.capacity - payload.target_quantity) // 2))
    if payload.target_quantity > payload.capacity:
        raise AppError(422, "SITE_CAPACITY_CONFLICT", "目标库存不能超过容量")
    if payload.safety_stock > payload.target_quantity or not payload.safety_stock <= low <= payload.target_quantity <= high <= payload.capacity:
        raise AppError(422, "SITE_THRESHOLD_CONFLICT", "必须满足安全库存≤低阈值≤目标库存≤高阈值≤容量")
    if payload.initial_quantity > payload.capacity:
        raise AppError(422, "SITE_INVENTORY_CONFLICT", "初始库存不能超过容量")
    with transaction() as conn:
        count = conn.execute("SELECT COUNT(*) AS value FROM sites").fetchone()["value"]
        if count >= 12:
            raise AppError(409, "SITE_LIMIT_REACHED", "虚拟站点最多配置 12 个")
        site_id = payload.site_id or new_id("SITE")
        now = utc_now()
        try:
            conn.execute(
                """INSERT INTO sites(id,name,x,y,capacity,current_quantity,target_quantity,safety_stock,low_threshold,high_threshold,site_type,status,quality_status,last_valid_at,demand_bias,version,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (site_id, payload.name.strip(), payload.x, payload.y, payload.capacity, payload.initial_quantity, payload.target_quantity, payload.safety_stock, low, high, payload.site_type, "ENABLED", "VALID", now, 0, 1, payload.source_label.value, get_settings().environment_kind, correlation_id, now),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise AppError(409, "SITE_DUPLICATED", "站点标识或名称已存在") from exc
            raise
        ledger_id = new_id("LED")
        conn.execute(
            """INSERT INTO inventory_ledger(id,site_id,entry_type,reference_id,before_quantity,after_quantity,delta,reason_code,reason,actor_id,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ledger_id, site_id, "SITE_INITIAL", site_id, 0, payload.initial_quantity, payload.initial_quantity, "SITE_CONFIGURATION", "站点创建初始库存", actor["id"], now, "default", payload.source_label.value, get_settings().environment_kind, correlation_id, now),
        )
        site = serialize_site(conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone())
        append_audit(conn, actor, "CREATE", "SITE", site_id, source_label=payload.source_label.value, correlation_id=correlation_id, details=site)
        append_outbox(conn, "site.created", site, payload.source_label.value, correlation_id)
        return site


def update_site_parameters(site_id: str, payload: SiteParametersRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    fields = ("capacity", "target_quantity", "safety_stock", "low_threshold", "high_threshold", "demand_bias")
    values = payload.model_dump(include=set(fields), exclude_none=True)
    if not payload.safety_stock <= payload.low_threshold <= payload.target_quantity <= payload.high_threshold <= payload.capacity:
        raise AppError(422, "SITE_THRESHOLD_CONFLICT", "必须满足安全库存 ≤ 低阈值 ≤ 目标库存 ≤ 高阈值 ≤ 容量")
    if not payload.reason.strip():
        raise AppError(422, "PARAMETER_REASON_REQUIRED", "请填写修改原因")
    with transaction() as conn:
        previous = conn.execute("SELECT * FROM sites WHERE id=? AND environment_kind=?", (site_id, get_settings().environment_kind)).fetchone()
        if previous is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        if previous["version"] != payload.expected_version:
            raise AppError(409, "SITE_PARAMETERS_STALE", "站点参数已变化，请刷新后重新核对")
        if previous["current_quantity"] > payload.capacity:
            raise AppError(409, "SITE_CAPACITY_BELOW_STOCK", "容量不能小于当前运营库存")
        values = {key: values.get(key, previous[key]) for key in fields}
        before = {key: previous[key] for key in fields}
        if values == before:
            return serialize_site(previous)
        conn.execute(
            """UPDATE sites SET capacity=?,target_quantity=?,safety_stock=?,low_threshold=?,high_threshold=?,demand_bias=?,
               version=version+1,correlation_id=? WHERE id=?""",
            (*(values[key] for key in fields), correlation_id, site_id),
        )
        site = serialize_site(conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone())
        append_audit(conn, actor, "UPDATE_PARAMETERS", "SITE", site_id, reason=payload.reason.strip(), source_label=site["source_label"],
                     correlation_id=correlation_id, details={"before": before, "after": values, "version": site["version"]})
        append_outbox(conn, "site.parameters_updated", {"site_id": site_id, "version": site["version"]}, site["source_label"], correlation_id)
        return site


def dashboard(actor: dict[str, Any]) -> dict[str, Any]:
    conn = connect()
    try:
        site_items: list[dict[str, Any]] = []
        for row in conn.execute("SELECT * FROM sites ORDER BY id").fetchall():
            site = serialize_site(row)
            observation = conn.execute("SELECT * FROM observations WHERE site_id=? ORDER BY rowid DESC LIMIT 1", (site["id"],)).fetchone()
            site["latest_observation"] = row_dict(observation) if observation else None
            if site["latest_observation"]:
                site["latest_observation"]["metadata"] = json_value(site["latest_observation"].pop("metadata_json"), {})
            ai_observation = conn.execute("""SELECT o.source_label, o.observed_at, o.count, o.quality_status,
                (SELECT c.calibrated_count FROM ai_calibrations c WHERE c.observation_id=o.id ORDER BY c.rowid DESC LIMIT 1) AS calibrated_count
                FROM observations o WHERE o.site_id=? AND o.processing_method='MODEL' ORDER BY o.rowid DESC LIMIT 1""", (site["id"],)).fetchone()
            site["ai_observed_count"] = (ai_observation["calibrated_count"] if ai_observation["calibrated_count"] is not None else ai_observation["count"]) if ai_observation else None
            site["ai_observed_at"] = ai_observation["observed_at"] if ai_observation else None
            site["ai_source_label"] = ai_observation["source_label"] if ai_observation else None
            site["ai_quality_status"] = ai_observation["quality_status"] if ai_observation else None
            site["forecasts"] = latest_forecast_items(conn, site["id"], site["environment_kind"])
            site["active_risks"] = conn.execute("SELECT COUNT(*) AS value FROM risk_events WHERE site_id=? AND status NOT IN ('NORMAL','RESOLVED')", (site["id"],)).fetchone()["value"]
            site["pending_suggestions"] = conn.execute("SELECT COUNT(*) AS value FROM suggestions WHERE site_id=? AND status='PENDING_REVIEW'", (site["id"],)).fetchone()["value"]
            active_sql = "SELECT COUNT(*) AS value FROM workorders WHERE (source_site_id=? OR target_site_id=?) AND status NOT IN ('COMPLETED','CANCELLED','REJECTED') AND assigned_to=?" if actor["role"] == "OPS" else "SELECT COUNT(*) AS value FROM workorders WHERE (source_site_id=? OR target_site_id=?) AND status NOT IN ('COMPLETED','CANCELLED','REJECTED')"
            active_parameters = (site["id"], site["id"], actor["id"]) if actor["role"] == "OPS" else (site["id"], site["id"])
            site["active_workorders"] = conn.execute(active_sql, active_parameters).fetchone()["value"]
            site["quantity_heat"] = round(site["current_quantity"] / site["capacity"], 4)
            if site["current_quantity"] < site["low_threshold"]:
                risk_level = "HIGH"
            elif site["current_quantity"] > site["high_threshold"]:
                risk_level = "HIGH"
            elif site["current_quantity"] < site["target_quantity"] or site["current_quantity"] > site["target_quantity"]:
                risk_level = "MEDIUM"
            else:
                risk_level = "LOW"
            site["risk_heat"] = {"level": risk_level, "target_delta": site["current_quantity"] - site["target_quantity"], "parameter_version": f"site-threshold-v{site['version']}", "parameter_status": "PROPOSED"}
            site_items.append(site)
        status_counts = {status: 0 for status in STATUS_LABELS}
        status_sql = "SELECT status,COUNT(*) AS value FROM workorders WHERE assigned_to=? GROUP BY status" if actor["role"] == "OPS" else "SELECT status,COUNT(*) AS value FROM workorders GROUP BY status"
        for item in conn.execute(status_sql, (actor["id"],) if actor["role"] == "OPS" else ()).fetchall():
            status_counts[item["status"]] = item["value"]
        routes = [row_dict(row) for row in conn.execute("SELECT * FROM routes ORDER BY id").fetchall()]
        suggestions = [with_suggestion_label(row_dict(row)) for row in conn.execute("SELECT * FROM suggestions WHERE status='PENDING_REVIEW' ORDER BY created_at DESC LIMIT 20").fetchall()]
        workorder_sql = "SELECT * FROM workorders WHERE assigned_to=? ORDER BY updated_at DESC LIMIT 20" if actor["role"] == "OPS" else "SELECT * FROM workorders ORDER BY updated_at DESC LIMIT 20"
        workorder_parameters = (actor["id"],) if actor["role"] == "OPS" else ()
        workorders = [with_status_label(row_dict(row)) for row in conn.execute(workorder_sql, workorder_parameters).fetchall()]
    finally:
        conn.close()
    return {
        "map": {"kind": "OFFLINE_SIMULATED_CAMPUS", "label": "模拟校园示意", "real_gis_integrated": False},
        "sites": site_items,
        "routes": routes,
        "suggestions": suggestions,
        "workorders": workorders,
        "workorder_status_counts": status_counts,
        "bus_lines": [{"id": "BUS-SIM-01", "name": "模拟校园巴士线", "source_label": "SIMULATED", "real_plan_modified": False}],
        "legend": {"quantity": "运营库存或 AI 观测数量", "risk": "运营库存与站点目标、低高阈值的比较", "unit": "辆"},
        "generated_at": utc_now(),
        "environment_kind": get_settings().environment_kind,
        "correlation_id": current_correlation_id(),
    }
