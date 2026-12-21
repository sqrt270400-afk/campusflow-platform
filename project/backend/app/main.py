import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Query, Request, Response, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import get_settings
from .database import connect, initialize_database, record_security_failure
from .realtime import manager, websocket_events
from .schemas import (
    AcceptanceRequest,
    AssignRequest,
    AutoDispatchRequest,
    CancelRequest,
    CleanupRequest,
    DispatchEvaluateRequest,
    ForecastTruthRequest,
    InventoryCalibrationRequest,
    InventoryCorrectionRequest,
    LoginRequest,
    ManualWorkorderRequest,
    ObservationCalibrationRequest,
    ObservationCreateRequest,
    ReplayRequest,
    SimulationEventRequest,
    SiteCreateRequest,
    SourceLabel,
    SubmissionRequest,
    SuggestionApproveRequest,
    VisionUploadRequest,
    WorkorderActionRequest,
    WorkorderReviewRequest,
    WorkorderReviseRequest,
    WorkorderStatus,
)
from .security import SESSION_COOKIE, get_current_user, public_user, require_roles
from .schemas import DispatchParametersRequest, SiteParametersRequest
from .services import ai_advice_service, auth_service, auto_dispatch_service, bus_service, cleanup_service, demo_data_service, dispatch_service, forecast_evaluation_service, forecast_service, inventory_service, region_service, report_service, simulation_service, site_service, upload_service, vision_service, workorder_service
from .services.site_timeline_service import site_timeline
from .services.submission_attachment_service import get_attachment, purge_expired_attachments
from .utils import AppError, current_correlation_id, new_id, set_correlation_id, utc_now


logger = logging.getLogger(__name__)
SUBMISSION_MAX_BODY_BYTES = 9 * 1024 * 1024
SUBMISSION_SCHEMA = SubmissionRequest.model_json_schema()
SUBMISSION_SCHEMA["properties"]["attachments"]["items"] = SUBMISSION_SCHEMA.pop("$defs")["SubmissionAttachment"]


async def maintain_submission_attachments() -> None:
    while True:
        try:
            await run_in_threadpool(purge_expired_attachments)
        except Exception:
            logger.exception("Could not purge expired workorder attachments")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    retention_task = asyncio.create_task(maintain_submission_attachments())
    try:
        yield
    finally:
        retention_task.cancel()
        with suppress(asyncio.CancelledError):
            await retention_task
        region_service.shutdown_model_worker()


app = FastAPI(title="校园潮汐预测与智能调度平台", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(get_settings().cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "X-Requested-With"],
    expose_headers=["X-Correlation-ID"],
)


def correlation(request: Request) -> str:
    return request.state.correlation_id


@app.middleware("http")
async def correlation_middleware(request: Request, call_next: Any):
    value = request.headers.get("X-Correlation-ID") or new_id("CORR")
    set_correlation_id(value)
    request.state.correlation_id = value
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = value
    return response


def error_body(code: str, message: str, correlation_id: str, details: Any = None) -> dict[str, Any]:
    body = {"code": code, "message": message, "correlation_id": correlation_id}
    if details is not None:
        body["details"] = details
    return body


def audit_failed_write(request: Request, reason: str) -> None:
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    actor = getattr(request.state, "user", None)
    record_security_failure(actor, f"{request.method} {request.url.path}", "HTTP_REQUEST", None, reason, request.state.correlation_id)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    audit_failed_write(request, exc.message)
    return JSONResponse(status_code=exc.status_code, content=error_body(exc.code, exc.message, request.state.correlation_id, exc.details))


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    audit_failed_write(request, str(exc.detail))
    return JSONResponse(status_code=exc.status_code, content=error_body(f"HTTP_{exc.status_code}", str(exc.detail), request.state.correlation_id))


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [{"loc": list(error["loc"]), "message": error["msg"], "type": error["type"]} for error in exc.errors()]
    audit_failed_write(request, "请求参数校验失败")
    return JSONResponse(status_code=422, content=error_body("VALIDATION_ERROR", "请求参数校验失败", request.state.correlation_id, details))


@app.exception_handler(Exception)
async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    audit_failed_write(request, "服务器内部错误")
    return JSONResponse(status_code=500, content=error_body("INTERNAL_ERROR", "服务器内部错误", request.state.correlation_id))


@app.get("/api/health")
def health() -> dict[str, Any]:
    conn = connect()
    try:
        conn.execute("SELECT 1").fetchone()
    finally:
        conn.close()
    return {"status": "ok", "database": "ok", "environment_kind": get_settings().environment_kind, "simulation_write_enabled": get_settings().simulation_write_enabled, "correlation_id": current_correlation_id()}


@app.get("/api/demo/snapshot")
def demo_snapshot(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return demo_data_service.get_snapshot()


@app.get("/api/regions")
def regions(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return region_service.list_regions()


@app.get("/api/campus/map")
def campus_map(actor: dict[str, Any] = Depends(get_current_user)) -> Any:
    return region_service.get_campus_map()


@app.get("/api/ai/status")
def ai_status(actor: dict[str, Any] = Depends(require_roles(*ai_advice_service.AI_ROLES))) -> dict[str, Any]:
    return ai_advice_service.status()


@app.post("/api/ai/advice")
def ai_advice(payload: ai_advice_service.AdviceRequest, actor: dict[str, Any] = Depends(require_roles(*ai_advice_service.AI_ROLES))) -> dict[str, str]:
    return ai_advice_service.generate_advice(payload, actor)


@app.get("/api/regions/results/{filename}")
def region_result(filename: str, actor: dict[str, Any] = Depends(get_current_user)) -> Any:
    return region_service.get_region_result(filename)


@app.get("/api/regions/{region_id}/image")
def region_image(region_id: str, asset: str = Query(default="default", max_length=24), actor: dict[str, Any] = Depends(get_current_user)) -> Any:
    return region_service.get_region_image(region_id, asset)


@app.get("/api/regions/{region_id}/video")
def region_video(region_id: str, actor: dict[str, Any] = Depends(get_current_user)) -> Any:
    return region_service.get_region_video(region_id)


@app.post("/api/regions/{region_id}/recognize")
def recognize_region(region_id: str, force: bool = Query(default=False), asset: str = Query(default="default", max_length=24), actor: dict[str, Any] = Depends(require_roles("DISP", "AI"))) -> dict[str, Any]:
    return region_service.recognize_region(region_id, force=force, asset_id=asset)


@app.post("/api/regions/{region_id}/recognize-upload")
async def recognize_region_upload(region_id: str, request: Request, authorized: bool = False, origin: region_service.RegionFrameOrigin = "upload", actor: dict[str, Any] = Depends(require_roles("DISP", "AI"))) -> dict[str, Any]:
    if not authorized:
        raise AppError(403, "UPLOAD_AUTHORIZATION_REQUIRED", "请确认有权使用此图片")
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type not in region_service.REGION_UPLOAD_TYPES:
        raise AppError(415, "UPLOAD_TYPE_FORBIDDEN", "请选择 JPG、PNG 或 WebP 图片")
    limit = get_settings().upload_max_bytes
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise AppError(413, "UPLOAD_TOO_LARGE", "图片超过当前环境的上传大小上限", {"max_bytes": limit})
        body.extend(chunk)
    return await run_in_threadpool(region_service.recognize_upload, region_id, body, media_type, actor["id"], origin)


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    result = auth_service.login(payload, correlation(request))
    token = result.pop("access_token")
    result.pop("token", None)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=get_settings().session_hours * 3600,
        httponly=True,
        secure=get_settings().environment_kind == "PROD",
        samesite="strict",
        path="/",
    )
    return result


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    result = auth_service.logout(actor, request.state.session_id, correlation(request))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return result


@app.get("/api/auth/me")
def me(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": public_user(actor), "correlation_id": current_correlation_id()}


@app.get("/api/sites")
def sites(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return site_service.list_sites()


@app.post("/api/sites")
def create_site(payload: SiteCreateRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP"))) -> dict[str, Any]:
    return site_service.create_site(payload, actor, current_correlation_id())


@app.put("/api/sites/{site_id}/parameters")
def update_site_parameters(site_id: str, payload: SiteParametersRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP"))) -> dict[str, Any]:
    return site_service.update_site_parameters(site_id, payload, actor, current_correlation_id())


@app.get("/api/dispatch/parameters")
def dispatch_parameters(actor: dict[str, Any] = Depends(require_roles("ADM", "DISP"))) -> dict[str, Any]:
    return dispatch_service.dispatch_parameters()


@app.put("/api/dispatch/parameters")
def update_dispatch_parameters(payload: DispatchParametersRequest, actor: dict[str, Any] = Depends(require_roles("ADM"))) -> dict[str, Any]:
    return dispatch_service.update_dispatch_parameters(payload, actor, current_correlation_id())


@app.get("/api/dashboard")
def dashboard(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return site_service.dashboard(actor)


@app.get("/api/sites/{site_id}/timeline")
def get_site_timeline(site_id: str, limit: int = Query(default=30, ge=1, le=100), actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return site_timeline(site_id, actor, limit)


@app.get("/api/inventory/ledger")
def inventory_ledger(site_id: str | None = None, source_label: SourceLabel | None = None, limit: int = Query(default=200, ge=1, le=500), actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return inventory_service.list_ledger(site_id, source_label.value if source_label else None, limit)


@app.get("/api/sites/{site_id}/inventory-history")
def inventory_history(site_id: str, start_date: date, end_date: date, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return inventory_service.site_inventory_history(site_id, start_date, end_date, actor)


@app.post("/api/inventory/calibrate")
def calibrate_inventory(payload: InventoryCalibrationRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP"))) -> dict[str, Any]:
    return inventory_service.calibrate_inventory(payload, actor, current_correlation_id())


@app.post("/api/vision/observations")
def create_observation(payload: ObservationCreateRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP", "AI"))) -> dict[str, Any]:
    return vision_service.create_observation(payload, actor, current_correlation_id())


@app.post("/api/vision/observations/{observation_id}/calibrate")
def calibrate_observation(observation_id: str, payload: ObservationCalibrationRequest, actor: dict[str, Any] = Depends(require_roles("AI"))) -> dict[str, Any]:
    return vision_service.calibrate_observation(observation_id, payload, actor, current_correlation_id())


@app.get("/api/vision/observations")
def observations(site_id: str | None = None, source_label: SourceLabel | None = None, limit: int = Query(default=200, ge=1, le=500), focus_id: str | None = None, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return vision_service.list_observations(site_id, source_label.value if source_label else None, limit, focus_id)


@app.get("/api/forecasts")
def forecasts(site_id: str, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return forecast_service.read_forecasts(site_id)


@app.post("/api/forecasts/generate", status_code=201)
def generate_forecasts(site_id: str, actor: dict[str, Any] = Depends(require_roles("DISP", "AI"))) -> dict[str, Any]:
    return forecast_service.generate_forecasts(site_id, actor, correlation_id=current_correlation_id())


@app.get("/api/forecasts/history")
def forecast_history(site_id: str, horizon_minutes: int, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if horizon_minutes not in {5, 15, 30}:
        raise AppError(422, "FORECAST_HORIZON_INVALID", "请选择 5、15 或 30 分钟")
    return forecast_service.forecast_history(site_id, horizon_minutes)


@app.post("/api/dispatch/auto-runs", status_code=202)
def create_auto_dispatch(payload: AutoDispatchRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return auto_dispatch_service.create_auto_dispatch(payload, actor, current_correlation_id())


@app.get("/api/dispatch/auto-runs")
def auto_dispatches(limit: int = Query(default=30, ge=1, le=100), actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return auto_dispatch_service.list_auto_dispatches(actor, limit)


@app.get("/api/dispatch/auto-runs/{run_id}")
def auto_dispatch_detail(run_id: str, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return auto_dispatch_service.get_auto_dispatch(run_id, actor)


@app.post("/api/dispatch/evaluate")
def evaluate_dispatch(payload: DispatchEvaluateRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP", "AI"))) -> dict[str, Any]:
    return dispatch_service.evaluate_dispatch(payload.site_id, actor, correlation_id=current_correlation_id())


@app.get("/api/dispatch/suggestions")
def suggestions(status: str | None = None, source_label: SourceLabel | None = None, limit: int = Query(default=200, ge=1, le=500), focus_id: str | None = None, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return dispatch_service.list_suggestions(status, source_label.value if source_label else None, limit, focus_id)


@app.post("/api/dispatch/suggestions/{suggestion_id}/approve")
def approve_suggestion(suggestion_id: str, payload: SuggestionApproveRequest | None = None, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.approve_suggestion(suggestion_id, payload or SuggestionApproveRequest(), actor, current_correlation_id())


@app.get("/api/workorders")
def workorders(status: WorkorderStatus | None = None, source_label: SourceLabel | None = None, limit: int = Query(default=200, ge=1, le=500), focus_id: str | None = None, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return workorder_service.list_workorders(actor, status.value if status else None, source_label.value if source_label else None, limit, focus_id)


@app.get("/api/workorders/manual-options")
def manual_workorder_options(actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.list_manual_options()


@app.post("/api/workorders/manual")
def create_manual_workorder(payload: ManualWorkorderRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.create_manual_workorder(payload, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/assign")
def assign_workorder(workorder_id: str, payload: AssignRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.assign_workorder(workorder_id, payload, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/accept")
def accept_workorder(workorder_id: str, actor: dict[str, Any] = Depends(require_roles("OPS"))) -> dict[str, Any]:
    return workorder_service.accept_workorder(workorder_id, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/reject")
def reject_workorder(workorder_id: str, payload: WorkorderActionRequest, actor: dict[str, Any] = Depends(require_roles("OPS"))) -> dict[str, Any]:
    return workorder_service.reject_workorder(workorder_id, payload, actor, current_correlation_id())


async def bounded_submission(request: Request) -> SubmissionRequest:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > SUBMISSION_MAX_BODY_BYTES:
            raise AppError(413, "SUBMISSION_TOO_LARGE", "提交内容超过大小限制")
        body.extend(chunk)
    try:
        return SubmissionRequest.model_validate_json(body)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        for error in errors:
            error["loc"] = ("body", *error["loc"])
        raise RequestValidationError(errors) from None


@app.post(
    "/api/workorders/{workorder_id}/submit",
    openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": SUBMISSION_SCHEMA}}}},
)
def submit_workorder(workorder_id: str, actor: dict[str, Any] = Depends(require_roles("OPS")), payload: SubmissionRequest = Depends(bounded_submission)) -> dict[str, Any]:
    return workorder_service.submit_workorder(workorder_id, payload, actor, current_correlation_id())


@app.get("/api/workorders/{workorder_id}/attachments/{attachment_id}")
def workorder_attachment(workorder_id: str, attachment_id: str, actor: dict[str, Any] = Depends(get_current_user)) -> Response:
    return Response(
        get_attachment(workorder_id, attachment_id, actor),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin"},
    )


@app.post("/api/workorders/{workorder_id}/acceptance")
def acceptance(workorder_id: str, payload: AcceptanceRequest | None = None, actor: dict[str, Any] = Depends(require_roles("ACC"))) -> dict[str, Any]:
    return workorder_service.accept_submission(workorder_id, payload or AcceptanceRequest(), actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/cancel")
def cancel_workorder(workorder_id: str, payload: CancelRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.cancel_workorder(workorder_id, payload, actor, current_correlation_id())


@app.get("/api/simulation/cases")
def simulation_cases(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return simulation_service.list_cases()


@app.post("/api/simulation/events")
def simulation_events(payload: SimulationEventRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP", "AI"))) -> dict[str, Any]:
    return simulation_service.process_event(payload, actor, correlation_id=current_correlation_id())


@app.post("/api/simulation/replay/{case_id}")
def replay(case_id: str, payload: ReplayRequest | None = None, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP", "AI"))) -> dict[str, Any]:
    options = payload or ReplayRequest()
    return simulation_service.replay_case(case_id, options.speed, actor, current_correlation_id())


@app.get("/api/reports")
def reports(source_label: SourceLabel | None = None, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return report_service.reports(actor, source_label.value if source_label else None)


@app.get("/api/operations")
def operations(actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return report_service.operations(actor, manager.active_count)


@app.get("/api/vision/upload-options")
def vision_upload_options(actor: dict[str, Any] = Depends(require_roles("AI", "DISP"))) -> dict[str, int]:
    return {"max_bytes": get_settings().upload_max_bytes}


@app.post("/api/vision/observations/upload")
def upload_observation(payload: VisionUploadRequest, actor: dict[str, Any] = Depends(require_roles("AI", "DISP"))) -> dict[str, Any]:
    return upload_service.upload_observation(payload, actor, current_correlation_id())


@app.get("/api/vision/observations/{observation_id}/image")
def vision_image(observation_id: str, actor: dict[str, Any] = Depends(require_roles("AI", "DISP", "ACC"))) -> Response:
    return upload_service.observation_image(observation_id)


@app.post("/api/dispatch/suggestions/{suggestion_id}/reject")
def reject_suggestion(suggestion_id: str, payload: WorkorderReviewRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.reject_suggestion(suggestion_id, payload, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/review")
def review_workorder(workorder_id: str, payload: WorkorderReviewRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.review_workorder(workorder_id, payload, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/revise")
def revise_workorder(workorder_id: str, payload: WorkorderReviseRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return workorder_service.revise_workorder(workorder_id, payload, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/return")
def return_workorder(workorder_id: str, payload: WorkorderActionRequest, actor: dict[str, Any] = Depends(require_roles("DISP", "OPS"))) -> dict[str, Any]:
    return workorder_service.return_workorder(workorder_id, payload, actor, current_correlation_id())


@app.post("/api/workorders/{workorder_id}/corrections")
def create_correction(workorder_id: str, payload: InventoryCorrectionRequest, actor: dict[str, Any] = Depends(require_roles("DISP"))) -> dict[str, Any]:
    return inventory_service.create_correction(workorder_id, payload, actor, current_correlation_id())


@app.get("/api/bus/assessments")
def bus_assessments(actor: dict[str, Any] = Depends(require_roles("ADM", "DISP", "AI", "ACC", "RO"))) -> dict[str, Any]:
    return bus_service.list_assessments()


@app.post("/api/forecasts/{forecast_id}/truth")
def register_forecast_truth(forecast_id: str, payload: ForecastTruthRequest, actor: dict[str, Any] = Depends(require_roles("AI"))) -> dict[str, Any]:
    return forecast_evaluation_service.register_truth(forecast_id, payload, actor, current_correlation_id())


@app.get("/api/forecasts/evaluation")
def forecast_evaluation(site_id: str | None = None, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return forecast_evaluation_service.evaluate(site_id)


@app.get("/api/simulation/cleanup/{replay_run_id}")
def preview_cleanup(replay_run_id: str, actor: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return cleanup_service.preview_cleanup(replay_run_id)


@app.post("/api/simulation/cleanup")
async def execute_cleanup(payload: CleanupRequest, actor: dict[str, Any] = Depends(require_roles("ADM", "DISP", "AI"))) -> dict[str, Any]:
    result = cleanup_service.execute_cleanup(payload.replay_run_id, actor, current_correlation_id())
    result["realtime_connections_closed"] = await manager.close_all()
    return result


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket_events(websocket)

FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or path.startswith("api/"):
                raise
            response = await super().get_response("index.html", scope)
        if response.status_code == 404 and not path.startswith("api/"):
            response = await super().get_response("index.html", scope)
        return response


if FRONTEND_DIST.is_dir():
    app.mount("/", SPAStaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
