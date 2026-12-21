from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox
from ..schemas import SourceLabel, WorkorderStatus
from ..utils import AppError, current_correlation_id, json_value, new_id, row_dict, utc_now


STATUS_LABELS = {
    WorkorderStatus.PENDING_REVIEW.value: "待审核",
    WorkorderStatus.PENDING_ASSIGNMENT.value: "待派发",
    WorkorderStatus.PENDING_ACCEPTANCE.value: "待接单",
    WorkorderStatus.IN_PROGRESS.value: "执行中",
    WorkorderStatus.PENDING_VERIFICATION.value: "待验收",
    WorkorderStatus.COMPLETED.value: "已完成",
    WorkorderStatus.CANCELLED.value: "已取消",
    WorkorderStatus.REJECTED.value: "已驳回",
}


SUGGESTION_LABELS = {
    "PENDING_REVIEW": "待人工审核",
    "APPROVED": "已审核",
    "COMPLETED": "已完成",
    "CANCELLED": "已取消",
    "EXPIRED": "已失效",
}


def validate_source_write(source_label: str) -> None:
    if source_label not in {item.value for item in SourceLabel}:
        raise AppError(422, "SOURCE_INVALID", "来源标签必须为 REAL、SIMULATED 或 REPLAY")
    if get_settings().environment_kind == "PROD" and source_label != "REAL":
        raise AppError(403, "SIMULATION_PROD_FORBIDDEN", "PROD 禁止仿真或回放写入")


def site_or_error(conn: Any, site_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    if row is None:
        raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
    return row_dict(row)


def workorder_or_error(conn: Any, workorder_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM workorders WHERE id=?", (workorder_id,)).fetchone()
    if row is None:
        raise AppError(404, "WORKORDER_NOT_FOUND", "工单不存在")
    return row_dict(row)


def with_status_label(workorder: dict[str, Any]) -> dict[str, Any]:
    result = dict(workorder)
    result["status_label"] = STATUS_LABELS.get(result["status"], result["status"])
    result["quantity_unit"] = "辆"
    return result


def with_suggestion_label(suggestion: dict[str, Any]) -> dict[str, Any]:
    result = dict(suggestion)
    result["status_label"] = SUGGESTION_LABELS[result["status"]]
    result["input_snapshot"] = json_value(result.pop("input_snapshot_json"), {})
    result["constraints"] = json_value(result.pop("constraints_json"), {})
    result["quantity_unit"] = "辆"
    return result


def insert_history(
    conn: Any,
    workorder: dict[str, Any],
    actor: dict[str, Any],
    action: str,
    from_status: str | None,
    to_status: str,
    reason: str,
    correlation_id: str,
) -> str:
    history_id = new_id("HIS")
    conn.execute(
        """INSERT INTO workorder_history(id,workorder_id,from_status,to_status,action,actor_id,reason,result,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            history_id,
            workorder["id"],
            from_status,
            to_status,
            action,
            actor["id"],
            reason,
            "SUCCESS",
            workorder["source_label"],
            get_settings().environment_kind,
            correlation_id,
            utc_now(),
        ),
    )
    return history_id


def finish_workorder_write(
    conn: Any,
    actor: dict[str, Any],
    action: str,
    workorder: dict[str, Any],
    previous_state: str | None,
    reason: str,
    correlation_id: str,
    details: dict[str, Any] | None = None,
) -> None:
    append_audit(
        conn,
        actor,
        action,
        "WORKORDER",
        workorder["id"],
        reason=reason,
        source_label=workorder["source_label"],
        correlation_id=correlation_id,
        previous_state=previous_state,
        details=details,
    )
    append_outbox(
        conn,
        "workorder.changed",
        with_status_label(workorder),
        workorder["source_label"],
        correlation_id,
        workorder.get("source_run_id") or "default",
    )


def require_transition(workorder: dict[str, Any], expected: str) -> None:
    if workorder["status"] != expected:
        raise AppError(
            409,
            "OA_TRANSITION_FORBIDDEN",
            f"当前状态 {workorder['status']} 不允许该操作，要求状态 {expected}",
            {"current_status": workorder["status"], "required_status": expected},
        )


def require_ops_owner(workorder: dict[str, Any], actor: dict[str, Any]) -> None:
    if actor["role"] != "OPS" or workorder.get("assigned_to") != actor["id"]:
        raise AppError(403, "WORKORDER_OWNER_FORBIDDEN", "运维人员只能操作分配给自己的工单")


def current_actor_correlation(correlation_id: str | None) -> str:
    return correlation_id or current_correlation_id()
