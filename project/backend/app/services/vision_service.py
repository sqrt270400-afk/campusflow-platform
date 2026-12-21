from typing import Any

from ..config import get_settings
from ..database import append_audit, append_outbox, connect, transaction
from ..schemas import ObservationCalibrationRequest, ObservationCreateRequest, ProcessingMethod, QualityStatus
from ..utils import AppError, current_correlation_id, json_text, json_value, new_id, row_dict, utc_now
from .common import validate_source_write


def serialize_observation(row: Any) -> dict[str, Any]:
    item = row_dict(row)
    item["metadata"] = json_value(item.pop("metadata_json"), {})
    item["quantity_unit"] = "辆" if item.get("count") is not None else None
    return item


def create_observation(
    payload: ObservationCreateRequest,
    actor: dict[str, Any],
    correlation_id: str,
    verified_model_result: dict[str, Any] | None = None,
    source_run_id: str = "default",
) -> dict[str, Any]:
    is_model = payload.processing_method == ProcessingMethod.MODEL
    if is_model and verified_model_result is None:
        raise AppError(
            503,
            "MODEL_PROVIDER_BLOCKED",
            "未配置已验证的真实模型提供方，MODEL 观测已阻断，不能使用预置计数冒充",
            {"status": "BLOCKED", "real_model_executed": False},
        )
    source_label = payload.source_label.value if payload.source_label else (ProcessingMethod.SIMULATED.value if payload.processing_method == ProcessingMethod.SIMULATED or payload.input_kind == "SIMULATED_CAMERA" else ProcessingMethod.REPLAY.value if payload.processing_method == ProcessingMethod.REPLAY else "REAL")
    validate_source_write(source_label)
    if payload.processing_method == ProcessingMethod.SIMULATED and source_label != "SIMULATED":
        raise AppError(422, "SOURCE_METHOD_MISMATCH", "SIMULATED 处理方式必须使用 SIMULATED 来源")
    if payload.processing_method == ProcessingMethod.REPLAY and source_label != "REPLAY":
        raise AppError(422, "SOURCE_METHOD_MISMATCH", "REPLAY 处理方式必须使用 REPLAY 来源")
    if source_label == "REPLAY" and payload.processing_method != ProcessingMethod.REPLAY:
        raise AppError(422, "SOURCE_METHOD_MISMATCH", "REPLAY 来源必须使用 REPLAY 处理方式")
    count = payload.count
    confidence = payload.confidence
    quality_status = payload.quality_status
    model_version = None
    inference_ms = None
    metadata = dict(payload.metadata)
    real_model_executed = False
    if is_model:
        result = verified_model_result or {}
        raw_count = result.get("count")
        model_version = result.get("model_version")
        inference_ms = result.get("inference_ms")
        if not isinstance(raw_count, int) or raw_count < 0 or not model_version or not isinstance(inference_ms, int) or inference_ms < 0:
            raise AppError(502, "MODEL_OUTPUT_INVALID", "真实模型输出缺少有效计数、版本或耗时")
        confidence = result.get("confidence")
        try:
            quality_status = QualityStatus(result.get("quality_status", "VALID"))
        except ValueError as exc:
            raise AppError(502, "MODEL_OUTPUT_INVALID", "真实模型质量状态无效") from exc
        count = raw_count if quality_status == QualityStatus.VALID else None
        metadata["model_execution"] = result
        if quality_status != QualityStatus.VALID:
            metadata["raw_model_count"] = raw_count
        real_model_executed = True
    if quality_status == QualityStatus.VALID and count is None:
        raise AppError(422, "OBSERVATION_COUNT_REQUIRED", "有效观测必须提供非负可见车辆计数")
    if quality_status != QualityStatus.VALID and count is not None:
        raise AppError(422, "UNKNOWN_COUNT_FORBIDDEN", "离线、无帧或低质量观测不能用数值替代未知")
    observation_id = new_id("OBS")
    now = utc_now()
    limitation = "当次真实本地模型推理；观测不等同运营库存且不直接修改库存" if is_model else "非当次 AI 推理；该观测不直接修改运营库存"
    with transaction() as conn:
        site = conn.execute("SELECT * FROM sites WHERE id=?", (payload.site_id,)).fetchone()
        if site is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        conn.execute(
            """INSERT INTO observations(id,site_id,input_kind,input_ref,processing_method,count,confidence,quality_status,model_version,inference_ms,observed_at,metadata_json,limitation,source_run_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (observation_id, payload.site_id, payload.input_kind, payload.input_ref, payload.processing_method.value, count, confidence, quality_status.value, model_version, inference_ms, payload.observed_at or now, json_text(metadata), limitation, source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
        )
        conn.execute("UPDATE sites SET quality_status=?,correlation_id=? WHERE id=?", (quality_status.value, correlation_id, payload.site_id))
        risk_id = None
        if quality_status != QualityStatus.VALID:
            risk_id = new_id("RISK")
            conn.execute(
                """INSERT INTO risk_events(id,site_id,risk_type,status,occurrence_count,suggestion_id,decision_snapshot_json,input_snapshot_json,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (risk_id, payload.site_id, "DEVICE_QUALITY", "REVIEW_REQUIRED", 1, None, json_text([{"check": "QUALITY", "passed": False, "quality_status": quality_status.value}, {"check": "AUTO_DISPATCH", "passed": False, "reason": "低质量仅允许人工复核"}]), json_text({"observation_id": observation_id, "last_valid_inventory": site["current_quantity"], "last_valid_at": site["last_valid_at"]}), now, source_run_id, source_label, get_settings().environment_kind, correlation_id, now),
            )
            append_outbox(conn, "device.review_required", {"risk_event_id": risk_id, "site_id": payload.site_id, "quality_status": quality_status.value, "last_valid_inventory": site["current_quantity"]}, source_label, correlation_id, source_run_id)
        observation = serialize_observation(conn.execute("SELECT * FROM observations WHERE id=?", (observation_id,)).fetchone())
        append_audit(conn, actor, "CREATE", "OBSERVATION", observation_id, source_label=source_label, correlation_id=correlation_id, details={"processing_method": payload.processing_method.value, "quality_status": quality_status.value, "inventory_changed": False, "real_model_executed": real_model_executed})
        append_outbox(conn, "observation.created", observation, source_label, correlation_id, source_run_id)
    return {"observation": observation, "risk_event_id": risk_id, "inventory_changed": False, "real_model_executed": real_model_executed, "correlation_id": correlation_id}


def calibrate_observation(observation_id: str, payload: ObservationCalibrationRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        observation = conn.execute("SELECT * FROM observations WHERE id=?", (observation_id,)).fetchone()
        if observation is None:
            raise AppError(404, "OBSERVATION_NOT_FOUND", "观测不存在")
        original = observation["count"]
        if original is None and observation["processing_method"] == "MODEL":
            candidate = json_value(observation["metadata_json"], {}).get("raw_model_count")
            if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate >= 0:
                original = candidate
        if original is None:
            raise AppError(409, "OBSERVATION_NOT_CALIBRATABLE", "无有效计数的观测不能进行数值校准")
        calibration_id = new_id("AICAL")
        now = utc_now()
        conn.execute(
            """INSERT INTO ai_calibrations(id,observation_id,original_count,calibrated_count,reason_code,reason,actor_id,source_label,environment_kind,correlation_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (calibration_id, observation_id, original, payload.calibrated_count, payload.reason_code, payload.reason, actor["id"], observation["source_label"], get_settings().environment_kind, correlation_id, now),
        )
        calibration = row_dict(conn.execute("SELECT * FROM ai_calibrations WHERE id=?", (calibration_id,)).fetchone())
        append_audit(conn, actor, "AI_COUNT_CALIBRATE", "OBSERVATION", observation_id, reason=payload.reason, source_label=observation["source_label"], correlation_id=correlation_id, previous_state=str(original), details={"calibrated_count": payload.calibrated_count, "inventory_changed": False})
        append_outbox(conn, "observation.calibrated", calibration, observation["source_label"], correlation_id)
    return {"calibration": calibration, "original_observation": serialize_observation(observation), "inventory_changed": False, "correlation_id": correlation_id}


def list_observations(site_id: str | None = None, source_label: str | None = None, limit: int = 200, focus_id: str | None = None) -> dict[str, Any]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if site_id:
        clauses.append("site_id=?")
        parameters.append(site_id)
    if source_label:
        clauses.append("source_label=?")
        parameters.append(source_label)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    parameters.extend([focus_id, limit])
    conn = connect()
    try:
        items = [serialize_observation(row) for row in conn.execute(f"SELECT * FROM observations {where} ORDER BY (id=?) DESC, created_at DESC,rowid DESC LIMIT ?", tuple(parameters)).fetchall()]
        calibrations = [row_dict(row) for row in conn.execute("SELECT * FROM ai_calibrations ORDER BY created_at DESC LIMIT 200").fetchall()]
    finally:
        conn.close()
    for item in items:
        related = [row for row in calibrations if row["observation_id"] == item["id"]]
        item["calibrations"] = related
        item["calibrated_count"] = related[0]["calibrated_count"] if related else None
    return {"items": items, "calibrations": calibrations, "count": len(items), "correlation_id": current_correlation_id()}
