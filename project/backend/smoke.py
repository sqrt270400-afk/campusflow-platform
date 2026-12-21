import base64
import json
import os
import secrets
import uuid
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "data"
DATABASE_PATH = DATA_DIR / f"smoke-{uuid.uuid4().hex}.db"
DEMO_PASSWORD = secrets.token_urlsafe(24)

from app.config import get_settings
from app.database import connect, initialize_database
from app.schemas import AcceptanceRequest, AssignRequest, CleanupRequest, ForecastTruthRequest, InventoryCorrectionRequest, LoginRequest, ObservationCalibrationRequest, ObservationCreateRequest, ProcessingMethod, SimulationEventRequest, SourceLabel, SubmissionRequest, SuggestionApproveRequest, VisionUploadRequest, WorkorderActionRequest, WorkorderReviewRequest, WorkorderReviseRequest
from app.security import resolve_token
from app.services import auth_service, cleanup_service, dispatch_service, forecast_evaluation_service, forecast_service, inventory_service, report_service, simulation_service, upload_service, vision_service, workorder_service
from app.utils import AppError


UPLOAD_PATHS: list[Path] = []


def configure_environment() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["CF_ENVIRONMENT"] = "TEST"
    os.environ["CF_DATABASE_PATH"] = str(DATABASE_PATH)
    os.environ["CF_PBKDF2_ITERATIONS"] = "100000"
    os.environ["CF_DEMO_PASSWORD"] = DEMO_PASSWORD
    os.environ["CF_MODEL_PROVIDER_ENABLED"] = "false"
    os.environ["CF_MODEL_ASSET_REVIEWED"] = "false"


def actor_for(username: str) -> dict:
    result = auth_service.login(LoginRequest(username=username, password=DEMO_PASSWORD), f"smoke-login-{username}")
    return resolve_token(result["access_token"])


def quantity(site_id: str) -> int:
    conn = connect()
    try:
        return conn.execute("SELECT current_quantity FROM sites WHERE id=?", (site_id,)).fetchone()[0]
    finally:
        conn.close()


def run() -> dict:
    configure_environment()
    initialize_database()
    actors = {username: actor_for(username) for username in ("admin", "dispatcher", "algorithm", "operator", "acceptor", "viewer")}
    before_observation_inventory = quantity("SITE-01")
    observation_result = vision_service.create_observation(ObservationCreateRequest(site_id="SITE-01", processing_method=ProcessingMethod.MANUAL, source_label=SourceLabel.SIMULATED, count=23, input_kind="IMAGE", input_ref="smoke-metadata"), actors["algorithm"], "smoke-observation")
    observation_id = observation_result["observation"]["id"]
    vision_service.calibrate_observation(observation_id, ObservationCalibrationRequest(calibrated_count=20, reason="冒烟复核"), actors["algorithm"], "smoke-ai-calibration")
    assert quantity("SITE-01") == before_observation_inventory
    forecast_result = forecast_service.generate_forecasts("SITE-01", actors["algorithm"], correlation_id="smoke-forecast")
    assert [item["horizon_minutes"] for item in forecast_result["items"]] == [5, 15, 30]
    evaluations = [dispatch_service.evaluate_dispatch("SITE-02", actors["dispatcher"], "SIMULATED", "smoke-dispatch", f"smoke-evaluate-{index}") for index in range(3)]
    assert evaluations[-1]["status"] == "PROPOSED"
    suggestion = evaluations[-1]["suggestion"]
    approved = workorder_service.approve_suggestion(suggestion["id"], SuggestionApproveRequest(), actors["dispatcher"], "smoke-approve")
    workorder_id = approved["workorder"]["id"]
    workorder_service.assign_workorder(workorder_id, AssignRequest(operator_id=actors["operator"]["id"]), actors["dispatcher"], "smoke-assign")
    workorder_service.accept_workorder(workorder_id, actors["operator"], "smoke-accept")
    workorder_service.submit_workorder(workorder_id, SubmissionRequest(actual_quantity=3, note="冒烟执行完成", evidence=["completion-metadata.json"]), actors["operator"], "smoke-submit")
    source_before = quantity(suggestion["source_site_id"])
    target_before = quantity(suggestion["target_site_id"])
    accepted = workorder_service.accept_submission(workorder_id, AcceptanceRequest(acceptance_key="smoke-acceptance-1"), actors["acceptor"], "smoke-acceptance")
    repeated = workorder_service.accept_submission(workorder_id, AcceptanceRequest(acceptance_key="smoke-acceptance-1"), actors["acceptor"], "smoke-acceptance-repeat")
    assert accepted["workorder"]["status"] == "COMPLETED"
    assert repeated["already_processed"] is True
    assert quantity(suggestion["source_site_id"]) == source_before - 3
    assert quantity(suggestion["target_site_id"]) == target_before + 3
    conn = connect()
    try:
        acceptance_ledger_count = conn.execute("SELECT COUNT(*) FROM inventory_ledger WHERE reference_id=?", (accepted["acceptance"]["id"],)).fetchone()[0]
    finally:
        conn.close()
    assert acceptance_ledger_count == 2
    site01_before_replay = quantity("SITE-01")
    replay = simulation_service.replay_case("RPL-PRE-CLASS", 1.0, actors["dispatcher"], "smoke-replay-pre")
    assert replay["source_label"] == "REPLAY"
    assert all(item["passed"] for item in replay["assertion_results"])
    site02_before_post_replay = quantity("SITE-02")
    post_replay = simulation_service.replay_case("RPL-POST-CLASS", 1.0, actors["dispatcher"], "smoke-replay-post")
    post_suggestion = next(item["evaluation"]["suggestion"] for item in reversed(post_replay["events"]) if item.get("evaluation") and item["evaluation"].get("suggestion"))
    rejected = workorder_service.reject_suggestion(post_suggestion["id"], WorkorderReviewRequest(decision="REJECT", reason="冒烟驳回建议"), actors["dispatcher"], "smoke-suggestion-reject")
    assert rejected["decision"] == "REJECTED" and not rejected["workorder_created"]
    for replay_result, run_correlation in ((post_replay, "smoke-cleanup-post"), (replay, "smoke-cleanup-pre")):
        preview = cleanup_service.preview_cleanup(replay_result["replay_run_id"])
        assert preview["confirmation_required"] and not preview["executed"]
        cleaned = cleanup_service.execute_cleanup(replay_result["replay_run_id"], actors["admin"], run_correlation)
        assert cleaned["executed"] and cleaned["evidence_checksum"]
    assert quantity("SITE-01") == site01_before_replay
    assert quantity("SITE-02") == site02_before_post_replay

    bus_payload = SimulationEventRequest(event_type="BUS_DEMAND", site_id="SITE-08", payload={"aggregate_passengers": 150, "vehicle_capacity": 50, "scheduled_trips": 2, "interval_minutes": 15, "schedule_version": "smoke-bus-v1"})
    bus_first = simulation_service.process_event(bus_payload, actors["dispatcher"], correlation_id="smoke-bus-first")
    first_pressure = bus_first["event"]["result"]["assessment"]["pressure_ratio"]
    simulation_service.process_event(SimulationEventRequest(event_type="INVENTORY_DELTA", site_id="SITE-01", delta=1), actors["dispatcher"], correlation_id="smoke-bike-only-change")
    bus_second = simulation_service.process_event(bus_payload, actors["dispatcher"], correlation_id="smoke-bus-second")
    assert bus_second["event"]["result"]["assessment"]["pressure_ratio"] == first_pressure
    bus_workorder_id = bus_first["event"]["result"]["workorder_id"]
    bus_inventory_before = quantity("SITE-08")
    rejected_bus = workorder_service.review_workorder(bus_workorder_id, WorkorderReviewRequest(decision="REJECT", reason="补充班次依据"), actors["dispatcher"], "smoke-bus-reject")
    assert rejected_bus["workorder"]["status"] == "REJECTED"
    revised_bus = workorder_service.revise_workorder(bus_workorder_id, WorkorderReviseRequest(reason="已补充独立聚合班次依据"), actors["dispatcher"], "smoke-bus-revise")
    assert revised_bus["revision"] == 1 and revised_bus["workorder"]["status"] == "PENDING_REVIEW"
    workorder_service.review_workorder(bus_workorder_id, WorkorderReviewRequest(decision="APPROVE", reason="独立客流依据完整"), actors["dispatcher"], "smoke-bus-approve")
    workorder_service.assign_workorder(bus_workorder_id, AssignRequest(operator_id=actors["operator"]["id"]), actors["dispatcher"], "smoke-bus-assign")
    workorder_service.accept_workorder(bus_workorder_id, actors["operator"], "smoke-bus-accept")
    returned_bus = workorder_service.return_workorder(bus_workorder_id, WorkorderActionRequest(reason="现场需重新分派"), actors["operator"], "smoke-bus-return")
    assert returned_bus["workorder"]["status"] == "PENDING_ASSIGNMENT"
    workorder_service.assign_workorder(bus_workorder_id, AssignRequest(operator_id=actors["operator"]["id"]), actors["dispatcher"], "smoke-bus-reassign")
    workorder_service.accept_workorder(bus_workorder_id, actors["operator"], "smoke-bus-reaccept")
    workorder_service.submit_workorder(bus_workorder_id, SubmissionRequest(actual_quantity=0, note="巴士人工复核完成，不修改真实计划", evidence=["bus-review-metadata.json"]), actors["operator"], "smoke-bus-submit")
    bus_accepted = workorder_service.accept_submission(bus_workorder_id, AcceptanceRequest(acceptance_key="smoke-bus-acceptance"), actors["acceptor"], "smoke-bus-acceptance")
    assert bus_accepted["workorder"]["status"] == "COMPLETED" and not bus_accepted["inventory_changed"]
    assert quantity("SITE-08") == bus_inventory_before

    second_forecast = forecast_service.generate_forecasts("SITE-01", actors["algorithm"], correlation_id="smoke-forecast-second")
    for forecast, actual, baseline, suffix in ((forecast_result["items"][0], 8, 7, "first"), (second_forecast["items"][0], 9, 8, "second")):
        forecast_evaluation_service.register_truth(forecast["id"], ForecastTruthRequest(actual_inflow=actual, actual_outflow=1, actual_quantity=actual, baseline_quantity=baseline, evidence_ref=f"smoke-truth-{suffix}"), actors["algorithm"], f"smoke-truth-{suffix}")
    evaluation = forecast_evaluation_service.evaluate("SITE-01")
    assert evaluation["status"] == "PENDING_VALIDATION" and evaluation["split"]["test_count"] == 1
    assert evaluation["formal_passed"] is None and evaluation["improvement_percentage"] is None

    correction_before = quantity(suggestion["source_site_id"])
    correction = inventory_service.create_correction(workorder_id, InventoryCorrectionRequest(site_id=suggestion["source_site_id"], new_quantity=correction_before + 1, reason="完成后发现盘点差异，追加独立更正", correction_key="smoke-correction-1"), actors["dispatcher"], "smoke-correction")
    correction_repeat = inventory_service.create_correction(workorder_id, InventoryCorrectionRequest(site_id=suggestion["source_site_id"], new_quantity=correction_before + 1, reason="重复更正请求", correction_key="smoke-correction-1"), actors["dispatcher"], "smoke-correction-repeat")
    assert not correction["workorder_reopened"] and correction_repeat["already_processed"]
    assert quantity(suggestion["source_site_id"]) == correction_before + 1

    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    upload_before_inventory = quantity("SITE-01")
    uploaded = upload_service.upload_observation(VisionUploadRequest(site_id="SITE-01", processing_method=ProcessingMethod.MANUAL, source_label=SourceLabel.SIMULATED, filename="review.png", content_type="image/png", content_base64=base64.b64encode(png).decode(), count=7, authorization_confirmed=True), actors["algorithm"], "smoke-upload")
    upload_path = get_settings().upload_dir / f"{uploaded['upload']['upload_id']}.png"
    UPLOAD_PATHS.append(upload_path)
    assert upload_path.is_file() and uploaded["observation"]["processing_method"] == "MANUAL"
    assert not uploaded["real_model_executed"] and quantity("SITE-01") == upload_before_inventory
    upload_dir = get_settings().upload_dir
    before_blocked = set(upload_dir.glob("UPL-*.png"))
    try:
        upload_service.upload_observation(VisionUploadRequest(site_id="SITE-01", processing_method=ProcessingMethod.MODEL, source_label=SourceLabel.REAL, filename="model.png", content_type="image/png", content_base64=base64.b64encode(png).decode(), authorization_confirmed=True), actors["algorithm"], "smoke-model-blocked")
    except AppError as error:
        assert error.code == "MODEL_PROVIDER_BLOCKED"
    else:
        raise AssertionError("未启用真实模型时必须阻断 MODEL 上传")
    assert set(upload_dir.glob("UPL-*.png")) == before_blocked

    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200 and health.json()["database"] == "ok"
        unauthorized = client.get("/api/sites")
        assert unauthorized.status_code == 401 and unauthorized.json()["code"] == "AUTH_REQUIRED"
        login = client.post("/api/auth/login", json={"username": "viewer", "password": DEMO_PASSWORD})
        assert login.status_code == 200
        assert "access_token" not in login.json() and "token" not in login.json()
        assert "campusflow_session" in login.cookies
        current = client.get("/api/auth/me")
        assert current.status_code == 200 and current.json()["user"]["role"] == "RO"
        forbidden = client.post("/api/dispatch/evaluate", json={"site_id": "SITE-01"})
        assert forbidden.status_code == 403 and forbidden.json()["code"] == "READ_ONLY_FORBIDDEN"
        timeline_path = f"/api/sites/{suggestion['source_site_id']}/timeline"
        summary = client.get(timeline_path).json()["items"]
        assert {event["kind"] for event in summary} <= {"risk", "ledger"}
        assert all(event["workorder_id"] is None and event["acceptance_id"] is None and event["suggestion_id"] is None for event in summary)
        assert client.post("/api/auth/login", json={"username": "dispatcher", "password": DEMO_PASSWORD}).status_code == 200
        events = client.get(timeline_path + "?limit=100").json()["items"]
        linked = [event for event in events if event["workorder_id"] == workorder_id]
        assert {"suggestion", "workorder", "acceptance", "ledger"} <= {event["kind"] for event in linked}
        ledger = next(event for event in linked if event["kind"] == "ledger")
        assert ledger["acceptance_id"] == accepted["acceptance"]["id"] and ledger["quantity"] == -3
        target_events = client.get(f"/api/sites/{suggestion['target_site_id']}/timeline?limit=100").json()["items"]
        assert any(event["kind"] == "ledger" and event["acceptance_id"] == ledger["acceptance_id"] and event["quantity"] == 3 for event in target_events)
        assert client.get(timeline_path + "?limit=1").json()["has_more"]
        assert client.get("/api/sites/missing/timeline").status_code == 404
        assert all(not ({"evidence_json", "assigned_to", "reason", "actor_id", "input_ref"} & set(event)) for event in events)
        assert client.get(f"/api/workorders?focus_id={workorder_id}&limit=1").json()["items"][0]["id"] == workorder_id
        assert client.post("/api/auth/login", json={"username": "operator", "password": DEMO_PASSWORD}).status_code == 200
        operator_events = client.get(timeline_path).json()["items"]
        assert any(event["workorder_id"] == workorder_id for event in operator_events)
        assert all(event["kind"] == "risk" or (event["workorder_id"] and not event["suggestion_id"]) for event in operator_events)

    monitoring = report_service.operations(actors["operator"])
    assert monitoring["metric_count"] == 9
    return {"status": "ok", "http_rbac_verified": True, "roles_authenticated": sorted(actors), "forecast_windows": [5, 15, 30], "workorder_status": accepted["workorder"]["status"], "repeated_acceptance": repeated["already_processed"], "source_delta": -3, "target_delta": 3, "replay_source": replay["source_label"], "replay_cleanup_restored": True, "bus_inventory_unchanged": True, "forecast_evaluation_status": evaluation["status"], "upload_method": uploaded["observation"]["processing_method"], "model_default_blocked": True, "correction_idempotent": True, "monitoring_metrics": monitoring["metric_count"]}


def cleanup() -> None:
    for upload_path in UPLOAD_PATHS:
        upload_path.unlink(missing_ok=True)
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(DATABASE_PATH) + suffix)
        if path.exists():
            path.unlink()


if __name__ == "__main__":
    try:
        summary = run()
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        cleanup()
