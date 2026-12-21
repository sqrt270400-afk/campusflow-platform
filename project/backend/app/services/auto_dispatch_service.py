import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..config import get_settings
from ..database import connect, transaction
from ..schemas import AcceptanceRequest, AssignRequest, AutoDispatchRequest, ManualWorkorderRequest, SubmissionRequest
from ..utils import AppError, new_id, row_dict, utc_now
from . import workorder_service
from .ai_advice_service import AdviceRequest, generate_advice

executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="campus-auto-dispatch")
ACTIVE_STATUSES = ("QUEUED", "ANALYZING", "ADVICE_READY", "WORKORDER_CREATED", "ASSIGNED", "EXECUTING", "SUBMITTED")


def _run_query() -> str:
    return """SELECT r.*, source.name AS source_name, target.name AS target_name, w.status AS workorder_status
              FROM auto_dispatch_runs r
              JOIN sites source ON source.id=r.source_site_id
              JOIN sites target ON target.id=r.target_site_id
              LEFT JOIN workorders w ON w.id=r.workorder_id"""


def _detail(run_id: str, actor: dict[str, Any] | None = None) -> dict[str, Any]:
    conn = connect()
    try:
        run = conn.execute(f"{_run_query()} WHERE r.id=?", (run_id,)).fetchone()
        if run is None:
            raise AppError(404, "AUTO_DISPATCH_NOT_FOUND", "自动调度运行不存在")
        item = row_dict(run)
        if actor and actor["role"] == "OPS" and item["operator_id"] != actor["id"] and item["requested_by"] != actor["id"]:
            raise AppError(403, "AUTO_DISPATCH_FORBIDDEN", "只能查看与本人相关的自动调度")
        item["events"] = [row_dict(row) for row in conn.execute("SELECT id,status,message,created_at FROM auto_dispatch_events WHERE run_id=? ORDER BY id", (run_id,)).fetchall()]
        return item
    finally:
        conn.close()


def list_auto_dispatches(actor: dict[str, Any], limit: int = 30) -> dict[str, Any]:
    conn = connect()
    try:
        where = "WHERE r.operator_id=:actor OR r.requested_by=:actor" if actor["role"] == "OPS" else ""
        rows = conn.execute(f"{_run_query()} {where} ORDER BY r.created_at DESC LIMIT :limit", {"actor": actor["id"], "limit": limit}).fetchall()
        return {"items": [row_dict(row) for row in rows]}
    finally:
        conn.close()


def get_auto_dispatch(run_id: str, actor: dict[str, Any]) -> dict[str, Any]:
    return _detail(run_id, actor)


def create_auto_dispatch(payload: AutoDispatchRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    if get_settings().environment_kind not in {"DEV", "TEST"}:
        raise AppError(403, "AUTO_DISPATCH_ENVIRONMENT_FORBIDDEN", "自动调度仅用于 DEV/TEST 模拟环境")
    if actor["role"] != "DISP":
        raise AppError(403, "AUTO_DISPATCH_ROLE_FORBIDDEN", "只有交通调度员可以启动自动调度")
    run_id = new_id("AUTO")
    created_at = utc_now()
    with transaction() as conn:
        existing = conn.execute("SELECT id FROM auto_dispatch_runs WHERE requested_by=? AND request_key=?", (actor["id"], payload.request_key)).fetchone()
        if existing:
            return _detail(existing["id"], actor)
        active = conn.execute(f"SELECT id FROM auto_dispatch_runs WHERE status IN ({','.join('?' * len(ACTIVE_STATUSES))}) LIMIT 1", ACTIVE_STATUSES).fetchone()
        if active:
            raise AppError(409, "AUTO_DISPATCH_ACTIVE", "已有自动调度正在执行，请等待当前流程结束")
        source = conn.execute("SELECT * FROM sites WHERE id=? AND status='ENABLED'", (payload.source_site_id,)).fetchone()
        target = conn.execute("SELECT * FROM sites WHERE id=? AND status='ENABLED'", (payload.target_site_id,)).fetchone()
        if source is None or target is None or source["id"] == target["id"]:
            raise AppError(422, "SITE_PAIR_INVALID", "请选择两个不同的启用站点")
        if source["source_label"] != "SIMULATED" or target["source_label"] != "SIMULATED":
            raise AppError(403, "AUTO_DISPATCH_SOURCE_FORBIDDEN", "自动调度仅允许 SIMULATED 站点，REAL 数据仍需人工审核")
        route = conn.execute("SELECT * FROM routes WHERE source_site_id=? AND target_site_id=? AND is_open=1", (source["id"], target["id"])).fetchone()
        if route is None:
            raise AppError(422, "ROUTE_NOT_AVAILABLE", "所选方向没有开放路线")
        quantity = source["current_quantity"] - source["safety_stock"] if payload.all_available else payload.planned_quantity
        if quantity is None or quantity <= 0:
            raise AppError(422, "AUTO_DISPATCH_QUANTITY_INVALID", "请输入数量，或选择可调出的全部库存")
        if quantity > 1000 or source["current_quantity"] - source["safety_stock"] < quantity:
            raise AppError(422, "SOURCE_STOCK_LIMIT", "调拨数量不能超过1000辆或来源站安全库存以上的可调数量")
        if target["current_quantity"] + quantity > target["capacity"]:
            raise AppError(422, "TARGET_CAPACITY_LIMIT", "调入后数量会超过目标站容量")
        operator = conn.execute("SELECT * FROM users WHERE role='OPS' AND active=1 AND capacity>=? ORDER BY capacity DESC,id LIMIT 1", (quantity,)).fetchone()
        if operator is None:
            raise AppError(422, "AUTO_OPERATOR_UNAVAILABLE", "没有容量足够的模拟执行人员")
        acceptor = conn.execute("SELECT * FROM users WHERE role='ACC' AND active=1 AND id<>? ORDER BY id LIMIT 1", (operator["id"],)).fetchone()
        if acceptor is None:
            raise AppError(422, "AUTO_ACCEPTOR_UNAVAILABLE", "没有可用的独立模拟验收人员")
        conn.execute("""INSERT INTO auto_dispatch_runs
            (id,request_key,requested_by,source_site_id,target_site_id,planned_quantity,reason,status,source_label,
             operator_id,acceptor_id,correlation_id,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,'QUEUED','SIMULATED',?,?,?,?,?)""",
            (run_id, payload.request_key, actor["id"], source["id"], target["id"], quantity, payload.reason, operator["id"], acceptor["id"], correlation_id, created_at, created_at))
        conn.execute("INSERT INTO auto_dispatch_events(run_id,status,message,created_at) VALUES (?,?,?,?)",
                     (run_id, "QUEUED", f"已接收调度意图：{source['name']} → {target['name']}，{quantity} 辆", created_at))
    executor.submit(_process_auto_dispatch, run_id)
    return _detail(run_id, actor)


def _actor(user_id: str) -> dict[str, Any]:
    conn = connect()
    try:
        row = conn.execute("SELECT id,username,display_name,role FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise AppError(422, "AUTO_ACTOR_UNAVAILABLE", "自动流程人员不存在")
        return row_dict(row)
    finally:
        conn.close()


def _transition(run_id: str, status: str, message: str, **fields: Any) -> None:
    allowed = {"workorder_id", "submission_id", "advice_text", "advice_model", "advice_snapshot_at", "error_code", "error_message"}
    assignments = ["status=?", "updated_at=?"]
    values: list[Any] = [status, utc_now()]
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"不支持的自动运行字段：{key}")
        assignments.append(f"{key}=?")
        values.append(value)
    if status in {"COMPLETED", "FAILED"}:
        assignments.append("completed_at=?")
        values.append(utc_now())
    values.append(run_id)
    with transaction() as conn:
        conn.execute(f"UPDATE auto_dispatch_runs SET {','.join(assignments)} WHERE id=?", values)
        conn.execute("INSERT INTO auto_dispatch_events(run_id,status,message,created_at) VALUES (?,?,?,?)", (run_id, status, message, utc_now()))
    time.sleep(.2)


def _process_auto_dispatch(run_id: str) -> None:
    run = _detail(run_id)
    correlation_id = run["correlation_id"]
    try:
        dispatcher = _actor(run["requested_by"])
        operator = _actor(run["operator_id"])
        acceptor = _actor(run["acceptor_id"])
        _transition(run_id, "ANALYZING", "AI 正在分析库存、路线、容量和调度建议")
        advice = generate_advice(AdviceRequest(scope="plan", item_id=run["source_site_id"], target_id=run["target_site_id"], quantity=run["planned_quantity"], question="请核对这次模拟调拨并给出执行建议"), dispatcher)
        _transition(run_id, "ADVICE_READY", "AI 调度建议已生成，开始自动创建工单", advice_text=advice["text"], advice_model=advice["model"], advice_snapshot_at=advice["snapshot_at"])
        created = workorder_service.create_manual_workorder(ManualWorkorderRequest(
            source_site_id=run["source_site_id"], target_site_id=run["target_site_id"], planned_quantity=run["planned_quantity"],
            reason=run["reason"], request_key=f"auto_{run_id.replace('-', '_')}"
        ), dispatcher, correlation_id)
        workorder_id = created["workorder"]["id"]
        _transition(run_id, "WORKORDER_CREATED", f"已自动生成工单 {workorder_id}", workorder_id=workorder_id)
        workorder_service.assign_workorder(workorder_id, AssignRequest(operator_id=run["operator_id"], reason="SIMULATED 自动派发"), dispatcher, correlation_id)
        _transition(run_id, "ASSIGNED", f"已自动派发给 {operator['display_name']}")
        workorder_service.accept_workorder(workorder_id, operator, correlation_id)
        _transition(run_id, "EXECUTING", "模拟执行员已接单，正在执行单车调拨")
        submitted = workorder_service.submit_workorder(workorder_id, SubmissionRequest(
            actual_quantity=run["planned_quantity"], note="SIMULATED 自动执行，按计划数量登记",
            evidence=[{"name": f"SIMULATED_AUTO_{run_id}.json", "content_type": "METADATA_ONLY", "reference": run_id}]
        ), operator, correlation_id)
        submission_id = submitted["submission"]["id"]
        _transition(run_id, "SUBMITTED", "执行结果已提交，独立模拟验收员正在自动验收", submission_id=submission_id)
        workorder_service.accept_submission(workorder_id, AcceptanceRequest(
            decision="APPROVE", submission_id=submission_id,
            acceptance_key=f"auto:{run_id}:{submission_id}:APPROVE", note="SIMULATED 自动验收，后端已复核库存、容量和路线"
        ), acceptor, correlation_id)
        _transition(run_id, "COMPLETED", f"自动调度已完成，{run['planned_quantity']} 辆单车已更新模拟库存台账")
    except Exception as error:
        code = getattr(error, "code", "AUTO_DISPATCH_FAILED")
        message = getattr(error, "message", str(error))
        _transition(run_id, "FAILED", f"自动调度停止：{message}", error_code=code, error_message=message)