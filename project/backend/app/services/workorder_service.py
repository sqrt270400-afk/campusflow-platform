import hashlib
import sqlite3
from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..schemas import AcceptanceRequest, AssignRequest, CancelRequest, ManualWorkorderRequest, SubmissionRequest, SuggestionApproveRequest, WorkorderActionRequest, WorkorderReviewRequest, WorkorderReviseRequest
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now
from .common import finish_workorder_write, insert_history, require_ops_owner, require_transition, validate_source_write, with_status_label, with_suggestion_label, workorder_or_error
from .inventory_service import change_inventory
from .submission_attachment_service import attachment_entries, prepare_attachment


ACTIVE_STATUSES = ("PENDING_REVIEW", "PENDING_ASSIGNMENT", "PENDING_ACCEPTANCE", "IN_PROGRESS", "PENDING_VERIFICATION")


def _submission(row: Any) -> dict[str, Any]:
    item = row_dict(row)
    item["evidence"] = json_value(item.pop("evidence_json"), [])
    item["quantity_unit"] = "辆"
    return item


def _acceptance(row: Any) -> dict[str, Any]:
    item = row_dict(row)
    item["evidence"] = json_value(item.pop("evidence_json"), [])
    item["snapshot"] = json_value(item.pop("snapshot_json"), {})
    item["quantity_unit"] = "辆"
    return item


def _workorder_detail(conn: Any, workorder_id: str) -> dict[str, Any]:
    item = with_status_label(workorder_or_error(conn, workorder_id))
    item["submissions"] = [_submission(row) for row in conn.execute("SELECT * FROM submissions WHERE workorder_id=? ORDER BY version", (workorder_id,)).fetchall()]
    item["acceptances"] = [_acceptance(row) for row in conn.execute("SELECT * FROM acceptances WHERE workorder_id=? ORDER BY created_at", (workorder_id,)).fetchall()]
    item["history"] = [row_dict(row) for row in conn.execute("SELECT * FROM workorder_history WHERE workorder_id=? ORDER BY rowid", (workorder_id,)).fetchall()]
    item["actual_quantity"] = item["submissions"][-1]["actual_quantity"] if item["submissions"] else None
    item["planned_quantity"] = item["suggested_quantity"]
    item["quantity"] = item["suggested_quantity"]
    item["assignee_id"] = item["assigned_to"]
    revisions = [row_dict(row) for row in conn.execute("SELECT * FROM workorder_revisions WHERE workorder_id=? ORDER BY revision", (workorder_id,)).fetchall()]
    for revision in revisions:
        revision["snapshot"] = json_value(revision.pop("snapshot_json"), {})
    item["revisions"] = revisions
    item["corrections"] = [row_dict(row) for row in conn.execute("SELECT * FROM inventory_corrections WHERE workorder_id=? ORDER BY created_at", (workorder_id,)).fetchall()]
    bus = conn.execute("SELECT * FROM bus_assessments WHERE workorder_id=?", (workorder_id,)).fetchone()
    if bus is not None:
        assessment = row_dict(bus)
        assessment["input_snapshot"] = json_value(assessment.pop("input_snapshot_json"), {})
        item["bus_assessment"] = assessment
    return item


def list_manual_options() -> dict[str, Any]:
    conn = connect()
    try:
        sites = [row_dict(row) for row in conn.execute("SELECT * FROM sites WHERE status='ENABLED' ORDER BY id").fetchall()]
        routes = [row_dict(row) for row in conn.execute("SELECT * FROM routes WHERE is_open=1 ORDER BY id").fetchall()]
        operators = [row_dict(row) for row in conn.execute("SELECT id,username,display_name,capacity FROM users WHERE role='OPS' AND active=1 ORDER BY id").fetchall()]
    finally:
        conn.close()
    return {"sites": sites, "routes": routes, "operators": operators}


def create_manual_workorder(payload: ManualWorkorderRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    validate_source_write("SIMULATED")
    environment = get_settings().environment_kind
    workorder_id = new_id("WO")
    if payload.request_key:
        scoped_key = json_text([environment, actor["id"], payload.request_key])
        workorder_id = f"WO-{hashlib.sha256(scoped_key.encode()).hexdigest()[:32]}"
    with transaction() as conn:
        if payload.request_key:
            existing = conn.execute("SELECT source_site_id,target_site_id,suggested_quantity FROM workorders WHERE id=?", (workorder_id,)).fetchone()
            if existing is not None:
                history = conn.execute("SELECT reason FROM workorder_history WHERE workorder_id=? AND action='MANUAL_CREATE' AND actor_id=?", (workorder_id, actor["id"])).fetchone()
                if tuple(existing) != (payload.source_site_id, payload.target_site_id, payload.planned_quantity) or history is None or history["reason"] != payload.reason:
                    raise AppError(409, "MANUAL_REQUEST_KEY_CONFLICT", "创建请求编号已用于不同的工单内容")
                return {"workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}
        if payload.source_site_id == payload.target_site_id:
            raise AppError(422, "SITE_PAIR_INVALID", "调出站点和调入站点必须不同")
        source = conn.execute("SELECT * FROM sites WHERE id=?", (payload.source_site_id,)).fetchone()
        target = conn.execute("SELECT * FROM sites WHERE id=?", (payload.target_site_id,)).fetchone()
        if source is None or target is None:
            raise AppError(404, "SITE_NOT_FOUND", "调出或调入站点不存在")
        if source["status"] != "ENABLED" or target["status"] != "ENABLED":
            raise AppError(409, "SITE_UNAVAILABLE", "调出和调入站点都必须处于启用状态")
        route = conn.execute("SELECT * FROM routes WHERE source_site_id=? AND target_site_id=?", (payload.source_site_id, payload.target_site_id)).fetchone()
        if route is None:
            raise AppError(422, "ROUTE_DIRECTION_INVALID", "两站之间不存在匹配调出、调入方向的路线")
        if not route["is_open"]:
            raise AppError(409, "ROUTE_CLOSED", "人工调拨路线未开放")
        quantity = payload.planned_quantity
        if source["current_quantity"] - quantity < source["safety_stock"]:
            raise AppError(409, "SOURCE_SAFETY_STOCK_VIOLATION", "计划调出数量会突破来源站安全库存")
        if target["current_quantity"] + quantity > target["capacity"]:
            raise AppError(409, "TARGET_CAPACITY_VIOLATION", "计划调入数量会突破目标站容量")
        if quantity > route["personnel_capacity"] or quantity > route["vehicle_capacity"]:
            raise AppError(409, "RESOURCE_CAPABILITY_VIOLATION", "计划数量超过路线人员或车辆能力")
        operator = conn.execute("SELECT 1 FROM users WHERE role='OPS' AND active=1 AND capacity>=? LIMIT 1", (quantity,)).fetchone()
        if operator is None:
            raise AppError(409, "PERSONNEL_CAPABILITY_EXCEEDED", "没有可承接该计划数量的启用 OPS 账号")
        now = utc_now()
        workorder = {
            "id": workorder_id,
            "suggestion_id": None,
            "workorder_type": "BIKE_TRANSFER",
            "source_site_id": payload.source_site_id,
            "target_site_id": payload.target_site_id,
            "route_id": route["id"],
            "suggested_quantity": quantity,
            "status": "PENDING_ASSIGNMENT",
            "assigned_to": None,
            "executor_id": None,
            "cancel_reason": None,
            "in_transit_disposition": None,
            "source_run_id": None,
            "source_label": "SIMULATED",
            "environment_kind": get_settings().environment_kind,
            "correlation_id": correlation_id,
            "created_at": now,
            "updated_at": now,
        }
        insert_statement = """INSERT INTO workorders(id,suggestion_id,workorder_type,source_site_id,target_site_id,route_id,suggested_quantity,status,assigned_to,executor_id,cancel_reason,in_transit_disposition,source_run_id,source_label,environment_kind,correlation_id,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""
        try:
            conn.execute(insert_statement, tuple(workorder.values()))
        except sqlite3.IntegrityError as exc:
            if "NOT NULL constraint failed: workorders.source_run_id" not in str(exc):
                raise
            workorder["source_run_id"] = "default"
            conn.execute(insert_statement, tuple(workorder.values()))
        insert_history(conn, workorder, actor, "MANUAL_CREATE", None, "PENDING_ASSIGNMENT", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "MANUAL_CREATE", workorder, None, payload.reason, correlation_id, {"manual": True, "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}


def approve_suggestion(suggestion_id: str, payload: SuggestionApproveRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        existing = conn.execute("SELECT * FROM workorders WHERE suggestion_id=?", (suggestion_id,)).fetchone()
        if existing is not None:
            append_audit(conn, actor, "APPROVE", "SUGGESTION", suggestion_id, result="ALREADY_PROCESSED", source_label=existing["source_label"], correlation_id=correlation_id, details={"workorder_id": existing["id"]})
            return {"workorder": _workorder_detail(conn, existing["id"]), "already_processed": True, "inventory_changed": False, "correlation_id": correlation_id}
        suggestion_row = conn.execute("SELECT * FROM suggestions WHERE id=?", (suggestion_id,)).fetchone()
        if suggestion_row is None:
            raise AppError(404, "SUGGESTION_NOT_FOUND", "调度建议不存在")
        suggestion = row_dict(suggestion_row)
        if suggestion["status"] != "PENDING_REVIEW":
            raise AppError(409, "SUGGESTION_STATE_FORBIDDEN", "只有待人工审核建议可以审核通过")
        if suggestion["valid_until"] <= utc_now():
            raise AppError(409, "SUGGESTION_EXPIRED", "建议已超过有效期，必须重新评估")
        route = conn.execute("SELECT * FROM routes WHERE id=?", (suggestion["route_id"],)).fetchone()
        source = conn.execute("SELECT * FROM sites WHERE id=?", (suggestion["source_site_id"],)).fetchone()
        target = conn.execute("SELECT * FROM sites WHERE id=?", (suggestion["target_site_id"],)).fetchone()
        feasible = route is not None and source is not None and target is not None and route["is_open"] and suggestion["quantity"] <= route["personnel_capacity"] and suggestion["quantity"] <= route["vehicle_capacity"] and source["current_quantity"] - suggestion["quantity"] >= source["safety_stock"] and target["current_quantity"] + suggestion["quantity"] <= target["capacity"]
        if not feasible:
            raise AppError(409, "SUGGESTION_CONSTRAINT_STALE", "审核时资源、道路或库存快照已变化，建议不能继续执行")
        workorder_id = new_id("WO")
        now = utc_now()
        workorder = {
            "id": workorder_id,
            "suggestion_id": suggestion_id,
            "workorder_type": "BIKE_TRANSFER",
            "source_site_id": suggestion["source_site_id"],
            "target_site_id": suggestion["target_site_id"],
            "route_id": suggestion["route_id"],
            "suggested_quantity": suggestion["quantity"],
            "status": "PENDING_ASSIGNMENT",
            "assigned_to": None,
            "executor_id": None,
            "cancel_reason": None,
            "in_transit_disposition": None,
            "source_run_id": suggestion["source_run_id"],
            "source_label": suggestion["source_label"],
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
        conn.execute("UPDATE suggestions SET status='APPROVED',correlation_id=? WHERE id=?", (correlation_id, suggestion_id))
        insert_history(conn, workorder, actor, "APPROVE", None, "PENDING_ASSIGNMENT", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "APPROVE", workorder, suggestion["status"], payload.reason, correlation_id, {"suggestion_id": suggestion_id, "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "already_processed": False, "inventory_changed": False, "correlation_id": correlation_id}


def reject_suggestion(suggestion_id: str, payload: WorkorderReviewRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    if payload.decision != "REJECT":
        raise AppError(422, "REVIEW_DECISION_INVALID", "建议驳回接口只接受 REJECT")
    with transaction() as conn:
        row = conn.execute("SELECT * FROM suggestions WHERE id=?", (suggestion_id,)).fetchone()
        if row is None:
            raise AppError(404, "SUGGESTION_NOT_FOUND", "调度建议不存在")
        if row["status"] != "PENDING_REVIEW":
            raise AppError(409, "SUGGESTION_STATE_FORBIDDEN", "只有待人工审核建议可以驳回")
        if conn.execute("SELECT 1 FROM workorders WHERE suggestion_id=?", (suggestion_id,)).fetchone():
            raise AppError(409, "SUGGESTION_STATE_FORBIDDEN", "已建单建议不能驳回")
        conn.execute("UPDATE suggestions SET status='CANCELLED',correlation_id=? WHERE id=?", (correlation_id, suggestion_id))
        conn.execute("UPDATE risk_events SET status='REJECTED',correlation_id=? WHERE id=?", (correlation_id, row["risk_event_id"]))
        updated = with_suggestion_label(row_dict(conn.execute("SELECT * FROM suggestions WHERE id=?", (suggestion_id,)).fetchone()))
        append_audit(conn, actor, "REJECT", "SUGGESTION", suggestion_id, reason=payload.reason, source_label=row["source_label"], correlation_id=correlation_id, previous_state=row["status"], details={"decision": "REJECTED", "inventory_changed": False})
        append_outbox(conn, "suggestion.rejected", {"suggestion": updated, "reason": payload.reason}, row["source_label"], correlation_id, row["source_run_id"])
    return {"suggestion": updated, "decision": "REJECTED", "workorder_created": False, "inventory_changed": False, "correlation_id": correlation_id}


def review_workorder(workorder_id: str, payload: WorkorderReviewRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        require_transition(workorder, "PENDING_REVIEW")
        new_status = "PENDING_ASSIGNMENT" if payload.decision == "APPROVE" else "REJECTED"
        now = utc_now()
        conn.execute("UPDATE workorders SET status=?,updated_at=?,correlation_id=? WHERE id=?", (new_status, now, correlation_id, workorder_id))
        if workorder["workorder_type"] == "BUS_CAPACITY_REVIEW":
            conn.execute("UPDATE risk_events SET status=?,correlation_id=? WHERE id IN (SELECT risk_event_id FROM bus_assessments WHERE workorder_id=?)", ("APPROVED" if payload.decision == "APPROVE" else "REJECTED", correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "REVIEW_APPROVE" if payload.decision == "APPROVE" else "REVIEW_REJECT", workorder["status"], new_status, payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "REVIEW", updated, workorder["status"], payload.reason, correlation_id, {"decision": payload.decision, "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "decision": payload.decision, "inventory_changed": False, "correlation_id": correlation_id}


def revise_workorder(workorder_id: str, payload: WorkorderReviseRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        require_transition(workorder, "REJECTED")
        revision = conn.execute("SELECT COALESCE(MAX(revision),0)+1 AS value FROM workorder_revisions WHERE workorder_id=?", (workorder_id,)).fetchone()["value"]
        revision_id = new_id("REV")
        conn.execute(
            """INSERT INTO workorder_revisions(id,workorder_id,revision,snapshot_json,actor_id,reason,created_at)
            VALUES(?,?,?,?,?,?,?)""",
            (revision_id, workorder_id, revision, json_text(workorder), actor["id"], payload.reason, utc_now()),
        )
        now = utc_now()
        conn.execute("UPDATE workorders SET status='PENDING_REVIEW',updated_at=?,correlation_id=? WHERE id=?", (now, correlation_id, workorder_id))
        if workorder["workorder_type"] == "BUS_CAPACITY_REVIEW":
            conn.execute("UPDATE risk_events SET status='PENDING_REVIEW',correlation_id=? WHERE id IN (SELECT risk_event_id FROM bus_assessments WHERE workorder_id=?)", (correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "REVISE", workorder["status"], "PENDING_REVIEW", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "REVISE", updated, workorder["status"], payload.reason, correlation_id, {"revision_id": revision_id, "revision": revision, "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "revision": revision, "inventory_changed": False, "correlation_id": correlation_id}


def return_workorder(workorder_id: str, payload: WorkorderActionRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        if actor["role"] == "OPS":
            require_ops_owner(workorder, actor)
        elif actor["role"] != "DISP":
            raise AppError(403, "RETURN_ROLE_FORBIDDEN", "只有被分配 OPS 或 DISP 可以退回重派")
        require_transition(workorder, "IN_PROGRESS")
        previous = workorder["status"]
        now = utc_now()
        conn.execute("UPDATE workorders SET status='PENDING_ASSIGNMENT',assigned_to=NULL,executor_id=NULL,updated_at=?,correlation_id=? WHERE id=?", (now, correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "RETURN", previous, "PENDING_ASSIGNMENT", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "RETURN", updated, previous, payload.reason, correlation_id, {"reassignment_required": True, "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}


def list_workorders(actor: dict[str, Any], status: str | None = None, source_label: str | None = None, limit: int = 200, focus_id: str | None = None) -> dict[str, Any]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if actor["role"] == "OPS":
        clauses.append("assigned_to=?")
        parameters.append(actor["id"])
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
        ids = [row["id"] for row in conn.execute(f"SELECT id FROM workorders {where} ORDER BY (id=?) DESC, updated_at DESC,rowid DESC LIMIT ?", tuple(parameters)).fetchall()]
        items = [_workorder_detail(conn, workorder_id) for workorder_id in ids]
    finally:
        conn.close()
    return {"items": items, "count": len(items), "data_scope": "ASSIGNED_ONLY" if actor["role"] == "OPS" else "AUTHORIZED_AGGREGATE", "correlation_id": current_correlation_id()}


def assign_workorder(workorder_id: str, payload: AssignRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    operator_id = payload.operator_id or payload.assignee_id
    if not operator_id:
        raise AppError(422, "OPERATOR_REQUIRED", "必须指定运维执行人")
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        require_transition(workorder, "PENDING_ASSIGNMENT")
        operator = conn.execute("SELECT * FROM users WHERE id=? AND role='OPS' AND active=1", (operator_id,)).fetchone()
        if operator is None:
            raise AppError(422, "OPERATOR_UNAVAILABLE", "执行人必须是启用的 OPS 账号")
        if operator["capacity"] < workorder["suggested_quantity"]:
            raise AppError(409, "PERSONNEL_CAPABILITY_EXCEEDED", "执行人员任务能力不足以承接该调拨数量")
        previous = workorder["status"]
        now = utc_now()
        conn.execute("UPDATE workorders SET status='PENDING_ACCEPTANCE',assigned_to=?,executor_id=NULL,updated_at=?,correlation_id=? WHERE id=?", (operator_id, now, correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "ASSIGN", previous, "PENDING_ACCEPTANCE", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "ASSIGN", updated, previous, payload.reason, correlation_id, {"operator_id": operator_id})
        return {"workorder": _workorder_detail(conn, workorder_id), "correlation_id": correlation_id}


def accept_workorder(workorder_id: str, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        require_ops_owner(workorder, actor)
        require_transition(workorder, "PENDING_ACCEPTANCE")
        previous = workorder["status"]
        now = utc_now()
        conn.execute("UPDATE workorders SET status='IN_PROGRESS',executor_id=?,updated_at=?,correlation_id=? WHERE id=?", (actor["id"], now, correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "ACCEPT", previous, "IN_PROGRESS", "运维人员接单", correlation_id)
        finish_workorder_write(conn, actor, "ACCEPT", updated, previous, "运维人员接单", correlation_id)
        return {"workorder": _workorder_detail(conn, workorder_id), "correlation_id": correlation_id}


def reject_workorder(workorder_id: str, payload: WorkorderActionRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        require_ops_owner(workorder, actor)
        require_transition(workorder, "PENDING_ACCEPTANCE")
        previous = workorder["status"]
        now = utc_now()
        conn.execute("UPDATE workorders SET status='PENDING_ASSIGNMENT',assigned_to=NULL,executor_id=NULL,updated_at=?,correlation_id=? WHERE id=?", (now, correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "REJECT", previous, "PENDING_ASSIGNMENT", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "REJECT", updated, previous, payload.reason, correlation_id, {"rejected_by": actor["id"], "reassignment_required": True})
        return {"workorder": _workorder_detail(conn, workorder_id), "correlation_id": correlation_id}


def _evidence(items: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, str):
            entry = {"name": item.strip(), "content_type": "METADATA_ONLY"}
        elif isinstance(item, dict):
            entry = {key: item[key] for key in ("name", "content_type", "size", "reference") if key in item}
            entry.setdefault("content_type", "METADATA_ONLY")
        else:
            raise AppError(422, "EVIDENCE_INVALID", "凭证必须是名称或元数据对象")
        if not entry.get("name") or not str(entry["name"]).strip():
            raise AppError(422, "EVIDENCE_NAME_REQUIRED", "每份凭证必须包含非空名称")
        entry["name"] = str(entry["name"]).strip()
        normalized.append(entry)
    return normalized


def submit_workorder(workorder_id: str, payload: SubmissionRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    evidence = _evidence(payload.evidence)
    if not evidence and not payload.attachments:
        raise AppError(422, "EVIDENCE_REQUIRED", "请添加凭证照片或凭证名称")
    if payload.attachments and not payload.attachments_reviewed:
        raise AppError(422, "ATTACHMENT_REVIEW_REQUIRED", "请确认已经检查照片并遮挡敏感信息")
    if payload.attachments:
        conn = connect()
        try:
            require_submission_owner(workorder_or_error(conn, workorder_id), actor)
        finally:
            conn.close()
    images = [prepare_attachment(attachment) for attachment in payload.attachments]
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        require_submission_owner(workorder, actor)
        if workorder["workorder_type"] == "BIKE_TRANSFER" and payload.actual_quantity <= 0:
            raise AppError(422, "ACTUAL_QUANTITY_INVALID", "单车调拨实际完成数量必须大于 0")
        version = conn.execute("SELECT COALESCE(MAX(version),0)+1 AS value FROM submissions WHERE workorder_id=?", (workorder_id,)).fetchone()["value"]
        submission_id = new_id("SUB")
        now = utc_now()
        attachments = attachment_entries(len(images), now) if images else []
        evidence.extend(attachments)
        conn.execute(
            """INSERT INTO submissions(id,workorder_id,version,actual_quantity,note,evidence_json,submitted_by,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (submission_id, workorder_id, version, payload.actual_quantity, payload.note, json_text(evidence), actor["id"], workorder["source_label"], get_settings().environment_kind, correlation_id, now),
        )
        if attachments:
            conn.executemany(
                "INSERT INTO submission_attachments(id,submission_id,expires_at,content) VALUES(?,?,?,?)",
                [(entry["attachment_id"], submission_id, entry["expires_at"], image) for entry, image in zip(attachments, images, strict=True)],
            )
        previous = workorder["status"]
        conn.execute("UPDATE workorders SET status='PENDING_VERIFICATION',updated_at=?,correlation_id=? WHERE id=?", (now, correlation_id, workorder_id))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "SUBMIT", previous, "PENDING_VERIFICATION", payload.note, correlation_id)
        finish_workorder_write(conn, actor, "SUBMIT", updated, previous, payload.note, correlation_id, {"submission_id": submission_id, "version": version, "evidence_count": len(evidence), "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "submission": _submission(conn.execute("SELECT * FROM submissions WHERE id=?", (submission_id,)).fetchone()), "correlation_id": correlation_id}


def require_submission_owner(workorder: dict[str, Any], actor: dict[str, Any]) -> None:
    require_ops_owner(workorder, actor)
    require_transition(workorder, "IN_PROGRESS")
    if workorder["executor_id"] != actor["id"]:
        raise AppError(403, "EXECUTOR_FORBIDDEN", "只有实际接单的执行人可以提交结果")


def accept_submission(workorder_id: str, payload: AcceptanceRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        if actor["role"] != "ACC":
            raise AppError(403, "ACCEPTOR_ROLE_REQUIRED", "只有 ACC 可以验收")
        if payload.acceptance_key:
            existing_key = conn.execute("SELECT * FROM acceptances WHERE acceptance_key=?", (payload.acceptance_key,)).fetchone()
            if existing_key is not None:
                latest_for_key = conn.execute("SELECT * FROM submissions WHERE workorder_id=? ORDER BY version DESC LIMIT 1", (workorder_id,)).fetchone() if not payload.submission_id else None
                expected_submission = payload.submission_id or (latest_for_key["id"] if latest_for_key is not None else None)
                if existing_key["workorder_id"] != workorder_id or existing_key["submission_id"] != expected_submission or existing_key["decision"] != payload.decision:
                    raise AppError(409, "ACCEPTANCE_KEY_CONFLICT", "验收编号已用于不同工单、提交版本或结论")
                append_audit(conn, actor, "ACCEPTANCE", "WORKORDER", workorder_id, result="ALREADY_PROCESSED", source_label=workorder["source_label"], correlation_id=correlation_id, details={"acceptance_id": existing_key["id"], "inventory_changed": False})
                return {"already_processed": True, "acceptance": _acceptance(existing_key), "workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}
        if workorder["status"] == "COMPLETED":
            existing = conn.execute("SELECT * FROM acceptances WHERE workorder_id=? AND decision='APPROVE' ORDER BY rowid DESC LIMIT 1", (workorder_id,)).fetchone()
            if payload.decision != "APPROVE" or (payload.submission_id and (existing is None or payload.submission_id != existing["submission_id"])):
                raise AppError(409, "ACCEPTANCE_ALREADY_COMPLETED", "工单已按其他提交版本或结论完成验收")
            append_audit(conn, actor, "ACCEPTANCE", "WORKORDER", workorder_id, result="ALREADY_PROCESSED", source_label=workorder["source_label"], correlation_id=correlation_id, details={"acceptance_id": existing["id"] if existing else None, "inventory_changed": False})
            return {"already_processed": True, "acceptance": _acceptance(existing) if existing else None, "workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}
        require_transition(workorder, "PENDING_VERIFICATION")
        latest = conn.execute("SELECT * FROM submissions WHERE workorder_id=? ORDER BY version DESC LIMIT 1", (workorder_id,)).fetchone()
        if latest is None:
            raise AppError(409, "SUBMISSION_REQUIRED", "工单没有可验收的提交版本")
        if payload.submission_id and payload.submission_id != latest["id"]:
            raise AppError(409, "SUBMISSION_VERSION_STALE", "只能验收最新提交版本")
        submission = latest
        acceptance_key = payload.acceptance_key or f"{workorder_id}:{submission['id']}:{payload.decision}"
        repeated = conn.execute("SELECT * FROM acceptances WHERE acceptance_key=?", (acceptance_key,)).fetchone()
        if repeated is not None:
            append_audit(conn, actor, "ACCEPTANCE", "WORKORDER", workorder_id, result="ALREADY_PROCESSED", source_label=workorder["source_label"], correlation_id=correlation_id, details={"acceptance_id": repeated["id"], "inventory_changed": False})
            return {"already_processed": True, "acceptance": _acceptance(repeated), "workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}
        if not workorder["executor_id"] or workorder["executor_id"] == actor["id"]:
            raise AppError(403, "SEPARATION_OF_DUTIES_FORBIDDEN", "验收人必须是非执行人的独立 ACC")
        evidence = json_value(submission["evidence_json"], [])
        if not evidence:
            raise AppError(409, "EVIDENCE_REQUIRED", "缺少完成凭证，不能验收")
        if payload.decision == "RETURN" and not payload.note.strip():
            raise AppError(422, "RETURN_REASON_REQUIRED", "验收退回必须填写补充或重做原因")
        now = utc_now()
        if payload.decision == "APPROVE" and any(isinstance(entry, dict) and entry.get("attachment_id") for entry in evidence):
            available_proof = conn.execute(
                "SELECT 1 FROM submission_attachments WHERE submission_id=? AND expires_at>? AND content IS NOT NULL LIMIT 1",
                (submission["id"], now),
            ).fetchone()
            if available_proof is None:
                raise AppError(409, "SUBMISSION_PHOTOS_EXPIRED", "本版本凭证照片已过期，请退回并要求执行人补拍")
        quantity = submission["actual_quantity"]
        acceptance_id = new_id("ACC")
        snapshot: dict[str, Any] = {"workorder_id": workorder_id, "submission_id": submission["id"], "submission_version": submission["version"], "actual_quantity": quantity, "inventory_changed": False}
        if payload.decision == "APPROVE" and workorder["workorder_type"] == "BIKE_TRANSFER":
            if quantity <= 0:
                raise AppError(409, "ACTUAL_QUANTITY_INVALID", "单车调拨验收数量必须大于 0")
            source = workorder_or_error(conn, workorder_id)
            source_site = conn.execute("SELECT * FROM sites WHERE id=?", (source["source_site_id"],)).fetchone()
            target_site = conn.execute("SELECT * FROM sites WHERE id=?", (source["target_site_id"],)).fetchone()
            route = conn.execute("SELECT * FROM routes WHERE id=?", (source["route_id"],)).fetchone()
            if route is None or not route["is_open"]:
                raise AppError(409, "ROUTE_CLOSED", "验收时路线不可通行")
            if source_site["current_quantity"] - quantity < source_site["safety_stock"]:
                raise AppError(409, "SOURCE_SAFETY_STOCK_VIOLATION", "按实际数量验收会突破来源站安全库存")
            if target_site["current_quantity"] + quantity > target_site["capacity"]:
                raise AppError(409, "TARGET_CAPACITY_VIOLATION", "按实际数量验收会突破目标站容量")
            if quantity > route["personnel_capacity"] or quantity > route["vehicle_capacity"]:
                raise AppError(409, "RESOURCE_CAPABILITY_VIOLATION", "实际数量超过人员或车辆能力")
            snapshot = {
                "workorder_id": workorder_id,
                "submission_id": submission["id"],
                "submission_version": submission["version"],
                "actual_quantity": quantity,
                "source": {"site_id": source_site["id"], "before": source_site["current_quantity"], "after": source_site["current_quantity"] - quantity, "delta": -quantity, "safety_stock": source_site["safety_stock"]},
                "target": {"site_id": target_site["id"], "before": target_site["current_quantity"], "after": target_site["current_quantity"] + quantity, "delta": quantity, "capacity": target_site["capacity"]},
                "inventory_changed": True,
            }
        conn.execute(
            """INSERT INTO acceptances(id,acceptance_key,workorder_id,submission_id,decision,actual_quantity,note,evidence_json,accepted_by,executor_id,snapshot_json,source_run_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (acceptance_id, acceptance_key, workorder_id, submission["id"], payload.decision, quantity, payload.note, submission["evidence_json"], actor["id"], workorder["executor_id"], json_text(snapshot), (workorder["source_run_id"] or "default"), workorder["source_label"], get_settings().environment_kind, correlation_id, now),
        )
        previous = workorder["status"]
        if payload.decision == "APPROVE" and workorder["workorder_type"] == "BIKE_TRANSFER":
            change_inventory(conn, workorder["source_site_id"], actor, "TRANSFER_ACCEPTANCE", acceptance_id, "BIKE_TRANSFER_OUT", "独立验收按实际数量调出", workorder["source_label"], correlation_id, (workorder["source_run_id"] or "default"), delta=-quantity)
            change_inventory(conn, workorder["target_site_id"], actor, "TRANSFER_ACCEPTANCE", acceptance_id, "BIKE_TRANSFER_IN", "独立验收按实际数量调入", workorder["source_label"], correlation_id, (workorder["source_run_id"] or "default"), delta=quantity)
        new_status = "COMPLETED" if payload.decision == "APPROVE" else "IN_PROGRESS"
        conn.execute("UPDATE workorders SET status=?,updated_at=?,correlation_id=? WHERE id=?", (new_status, now, correlation_id, workorder_id))
        if payload.decision == "APPROVE" and workorder["suggestion_id"]:
            conn.execute("UPDATE suggestions SET status='COMPLETED',correlation_id=? WHERE id=?", (correlation_id, workorder["suggestion_id"]))
        updated = workorder_or_error(conn, workorder_id)
        reason = payload.note or ("独立验收通过" if payload.decision == "APPROVE" else "验收退回")
        insert_history(conn, updated, actor, "ACCEPTANCE_APPROVE" if payload.decision == "APPROVE" else "ACCEPTANCE_RETURN", previous, new_status, reason, correlation_id)
        finish_workorder_write(conn, actor, "ACCEPTANCE", updated, previous, reason, correlation_id, {"acceptance_id": acceptance_id, "acceptance_key": acceptance_key, "snapshot": snapshot, "inventory_changed": snapshot["inventory_changed"]})
        return {"already_processed": False, "acceptance": _acceptance(conn.execute("SELECT * FROM acceptances WHERE id=?", (acceptance_id,)).fetchone()), "workorder": _workorder_detail(conn, workorder_id), "inventory_changed": snapshot["inventory_changed"], "correlation_id": correlation_id}


def cancel_workorder(workorder_id: str, payload: CancelRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        workorder = workorder_or_error(conn, workorder_id)
        if workorder["status"] not in ACTIVE_STATUSES:
            raise AppError(409, "OA_TRANSITION_FORBIDDEN", "已完成、已取消或已驳回工单不能取消或重开")
        previous = workorder["status"]
        now = utc_now()
        conn.execute("UPDATE workorders SET status='CANCELLED',cancel_reason=?,in_transit_disposition=?,updated_at=?,correlation_id=? WHERE id=?", (payload.reason, payload.in_transit_disposition, now, correlation_id, workorder_id))
        if workorder["suggestion_id"]:
            conn.execute("UPDATE suggestions SET status='CANCELLED',correlation_id=? WHERE id=?", (correlation_id, workorder["suggestion_id"]))
        updated = workorder_or_error(conn, workorder_id)
        insert_history(conn, updated, actor, "CANCEL", previous, "CANCELLED", payload.reason, correlation_id)
        finish_workorder_write(conn, actor, "CANCEL", updated, previous, payload.reason, correlation_id, {"in_transit_disposition": payload.in_transit_disposition, "inventory_changed": False})
        return {"workorder": _workorder_detail(conn, workorder_id), "inventory_changed": False, "correlation_id": correlation_id}
