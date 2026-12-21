from collections import defaultdict
from typing import Any

from ..config import get_settings
from ..database import append_audit, connect, transaction
from ..schemas import ForecastTruthRequest
from ..utils import AppError, current_correlation_id, json_value, new_id, row_dict, utc_now


def register_truth(forecast_id: str, payload: ForecastTruthRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    with transaction() as conn:
        forecast = conn.execute("SELECT * FROM forecasts WHERE id=?", (forecast_id,)).fetchone()
        if forecast is None:
            raise AppError(404, "FORECAST_NOT_FOUND", "预测记录不存在")
        truth_id = new_id("TRUTH")
        now = utc_now()
        try:
            conn.execute(
                """INSERT INTO forecast_truth(id,forecast_id,actual_inflow,actual_outflow,actual_quantity,baseline_quantity,baseline_version,evidence_ref,actor_id,source_run_id,source_label,environment_kind,correlation_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (truth_id, forecast_id, payload.actual_inflow, payload.actual_outflow, payload.actual_quantity, payload.baseline_quantity, payload.baseline_version, payload.evidence_ref, actor["id"], forecast["source_run_id"], forecast["source_label"], get_settings().environment_kind, correlation_id, now),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise AppError(409, "FORECAST_TRUTH_EXISTS", "该预测已登记真值，不能覆盖历史评估输入") from exc
            raise
        append_audit(conn, actor, "REGISTER_TRUTH", "FORECAST", forecast_id, source_label=forecast["source_label"], correlation_id=correlation_id, details={"truth_id": truth_id, "evidence_ref": payload.evidence_ref, "baseline_version": payload.baseline_version})
        truth = row_dict(conn.execute("SELECT * FROM forecast_truth WHERE id=?", (truth_id,)).fetchone())
    return {"truth": truth, "correlation_id": correlation_id}


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"sample_count": 0, "candidate_mae": None, "baseline_mae": None, "comparison": "INSUFFICIENT_SAMPLES"}
    candidate = round(sum(abs(row["candidate_error"]) for row in rows) / len(rows), 6)
    baseline = round(sum(abs(row["baseline_error"]) for row in rows) / len(rows), 6)
    comparison = "CANDIDATE_LOWER_MAE_PENDING_VALIDATION" if candidate < baseline else "CANDIDATE_NOT_LOWER_MAE_PENDING_VALIDATION" if candidate > baseline else "EQUAL_MAE_PENDING_VALIDATION"
    return {"sample_count": len(rows), "candidate_mae": candidate, "baseline_mae": baseline, "comparison": comparison, "quantity_unit": "辆", "formal_passed": None}


def evaluate(site_id: str | None = None) -> dict[str, Any]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if site_id:
        clauses.append("f.site_id=?")
        parameters.append(site_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = connect()
    try:
        records = conn.execute(
            f"""SELECT f.id AS forecast_id,f.site_id,f.horizon_minutes,f.generated_at,f.target_at,f.projected_quantity,f.source_label,f.source_run_id,
            t.actual_inflow,t.actual_outflow,t.actual_quantity,t.baseline_quantity,t.baseline_version,t.evidence_ref,t.created_at AS truth_created_at
            FROM forecasts f JOIN forecast_truth t ON t.forecast_id=f.id {where} ORDER BY f.generated_at,f.rowid""",
            tuple(parameters),
        ).fetchall()
    finally:
        conn.close()
    samples: list[dict[str, Any]] = []
    for record in records:
        item = row_dict(record)
        item["candidate_error"] = item["projected_quantity"] - item["actual_quantity"]
        item["baseline_error"] = item["baseline_quantity"] - item["actual_quantity"]
        item["candidate_absolute_error"] = abs(item["candidate_error"])
        item["baseline_absolute_error"] = abs(item["baseline_error"])
        samples.append(item)
    if not samples:
        return {"status": "NOT_EXECUTED", "reason": "没有同时登记预测、真值和同集历史均值的样本", "items": [], "formal_passed": None, "correlation_id": current_correlation_id()}
    split_index = max(1, int(len(samples) * 0.7))
    if split_index >= len(samples):
        return {"status": "INSUFFICIENT_SAMPLES", "reason": "按时间顺序切分后没有独立 TEST 样本，至少需要两个有序样本", "sample_count": len(samples), "items": samples, "formal_passed": None, "correlation_id": current_correlation_id()}
    validation = samples[:split_index]
    test = samples[split_index:]
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for sample in test:
        groups[(sample["site_id"], sample["horizon_minutes"])].append(sample)
    return {
        "status": "PENDING_VALIDATION",
        "split": {"method": "CHRONOLOGICAL", "validation_count": len(validation), "test_count": len(test), "random_shuffle": False, "validation_last_generated_at": validation[-1]["generated_at"], "test_first_generated_at": test[0]["generated_at"]},
        "validation_metrics": _metrics(validation),
        "test_metrics": _metrics(test),
        "by_site_and_horizon": [{"site_id": key[0], "horizon_minutes": key[1], **_metrics(value)} for key, value in sorted(groups.items())],
        "items": samples,
        "q07_status": "OPEN",
        "formal_passed": None,
        "improvement_percentage": None,
        "correlation_id": current_correlation_id(),
    }