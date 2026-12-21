from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SourceLabel(str, Enum):
    REAL = "REAL"
    SIMULATED = "SIMULATED"
    REPLAY = "REPLAY"


class EnvironmentKind(str, Enum):
    DEV = "DEV"
    TEST = "TEST"
    PROD = "PROD"


class ProcessingMethod(str, Enum):
    MODEL = "MODEL"
    MANUAL = "MANUAL"
    SIMULATED = "SIMULATED"
    REPLAY = "REPLAY"


class QualityStatus(str, Enum):
    VALID = "VALID"
    OFFLINE = "OFFLINE"
    NO_FRAME = "NO_FRAME"
    BLURRY = "BLURRY"
    OCCLUDED = "OCCLUDED"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    STALE = "STALE"


class WorkorderStatus(str, Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    PENDING_ASSIGNMENT = "PENDING_ASSIGNMENT"
    PENDING_ACCEPTANCE = "PENDING_ACCEPTANCE"
    IN_PROGRESS = "IN_PROGRESS"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(RequestModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class SiteCreateRequest(RequestModel):
    site_id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    capacity: int = Field(gt=0, le=100000)
    target_quantity: int = Field(ge=0)
    safety_stock: int = Field(ge=0)
    low_threshold: int | None = Field(default=None, ge=0)
    high_threshold: int | None = Field(default=None, ge=0)
    initial_quantity: int = Field(default=0, ge=0)
    site_type: str = Field(default="FIXED", max_length=32)
    source_label: SourceLabel = SourceLabel.SIMULATED


class InventoryCalibrationRequest(RequestModel):
    site_id: str
    new_quantity: int = Field(ge=0)
    expected_quantity: int | None = Field(default=None, ge=0)
    reason_code: str = Field(default="PHYSICAL_COUNT", min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=500)
    source_label: SourceLabel = SourceLabel.SIMULATED


class SiteParametersRequest(RequestModel):
    expected_version: int = Field(ge=1)
    capacity: int = Field(gt=0, le=100000)
    target_quantity: int = Field(ge=0)
    safety_stock: int = Field(ge=0)
    low_threshold: int = Field(ge=0)
    high_threshold: int = Field(ge=0)
    demand_bias: float | None = Field(default=None, ge=-3, le=3)
    reason: str = Field(min_length=1, max_length=500)


class DispatchParametersRequest(RequestModel):
    expected_version: str = Field(min_length=1, max_length=100)
    consecutive_k: int = Field(ge=1, le=20)
    minimum_quantity: int = Field(ge=3, le=1000)
    duration_minutes: int = Field(ge=0, le=1440)
    cooldown_minutes: int = Field(ge=0, le=1440)
    max_task_quantity: int = Field(ge=3, le=1000)
    suggestion_valid_minutes: int | None = Field(default=None, ge=5, le=1440)
    route_travel_weight: float | None = Field(default=None, ge=0, le=10)
    route_distance_weight: float | None = Field(default=None, ge=0, le=10)
    route_cost_weight: float | None = Field(default=None, ge=0, le=10)
    forecast_recent_window: int | None = Field(default=None, ge=3, le=20)
    forecast_sensitivity: float | None = Field(default=None, ge=0, le=2)
    reason: str = Field(min_length=1, max_length=500)


class ObservationCreateRequest(RequestModel):
    site_id: str
    processing_method: ProcessingMethod
    source_label: SourceLabel | None = None
    input_kind: Literal["IMAGE", "RECORDED_VIDEO", "SIMULATED_CAMERA"] = "SIMULATED_CAMERA"
    input_ref: str | None = Field(default=None, max_length=500)
    count: int | None = Field(default=None, ge=0)
    confidence: float | None = Field(default=None, ge=0, le=1)
    quality_status: QualityStatus = QualityStatus.VALID
    observed_at: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ObservationCalibrationRequest(RequestModel):
    calibrated_count: int = Field(ge=0)
    reason_code: str = Field(default="VISIBLE_COUNT_REVIEW", min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=500)


class DispatchEvaluateRequest(RequestModel):
    site_id: str


class SuggestionApproveRequest(RequestModel):
    reason: str = Field(default="人工审核通过", min_length=1, max_length=500)


class ManualWorkorderRequest(RequestModel):
    source_site_id: str
    target_site_id: str
    planned_quantity: int = Field(gt=0, le=1000)
    reason: str = Field(min_length=1, max_length=500)
    request_key: str | None = Field(default=None, min_length=16, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class AutoDispatchRequest(RequestModel):
    source_site_id: str
    target_site_id: str
    planned_quantity: int | None = Field(default=None, gt=0, le=1000)
    all_available: bool = False
    reason: str = Field(min_length=5, max_length=500)
    request_key: str = Field(min_length=16, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class AssignRequest(RequestModel):
    operator_id: str | None = None
    assignee_id: str | None = None
    reason: str = Field(default="调度派发", min_length=1, max_length=500)


class WorkorderActionRequest(RequestModel):
    reason: str = Field(min_length=1, max_length=500)


ATTACHMENT_MAX_BYTES = 2 * 1024 * 1024
ATTACHMENT_MAX_ENCODED = ((ATTACHMENT_MAX_BYTES + 2) // 3) * 4


class SubmissionAttachment(RequestModel):
    image_base64: str = Field(min_length=1, max_length=ATTACHMENT_MAX_ENCODED)


class SubmissionRequest(RequestModel):
    actual_quantity: int = Field(ge=0)
    note: str = Field(min_length=1, max_length=2000)
    evidence: list[Any] = Field(default_factory=list, max_length=20)
    attachments: list[SubmissionAttachment] = Field(default_factory=list, max_length=3)
    attachments_reviewed: bool = False


class AcceptanceRequest(RequestModel):
    decision: Literal["APPROVE", "RETURN"] = "APPROVE"
    submission_id: str | None = None
    acceptance_key: str | None = Field(default=None, max_length=200)
    note: str = Field(default="", max_length=2000)


class CancelRequest(RequestModel):
    reason: str = Field(min_length=1, max_length=1000)
    in_transit_disposition: str = Field(default="MANUAL_REVIEW", min_length=1, max_length=500)


class SimulationEventRequest(RequestModel):
    event_type: Literal[
        "INVENTORY_DELTA",
        "INVENTORY_SET",
        "EVALUATE",
        "DEVICE_QUALITY",
        "ROUTE_STATUS",
        "CLASS_TIDE",
        "BUS_DEMAND",
    ]
    site_id: str | None = None
    route_id: str | None = None
    delta: int | None = None
    quantity: int | None = Field(default=None, ge=0)
    quality_status: QualityStatus | None = None
    is_open: bool | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ReplayRequest(RequestModel):
    speed: float = Field(default=1.0, gt=0, le=100)

class VisionUploadRequest(RequestModel):
    site_id: str
    processing_method: ProcessingMethod
    source_label: SourceLabel | None = None
    input_kind: Literal["IMAGE", "RECORDED_VIDEO"] = "IMAGE"
    filename: str = Field(min_length=1, max_length=255, pattern=r"^[^\\/]+$")
    content_type: str = Field(min_length=1, max_length=100)
    content_base64: str = Field(min_length=1, max_length=70_000_000)
    count: int | None = Field(default=None, ge=0)
    quality_status: QualityStatus = QualityStatus.VALID
    observed_at: str | None = None
    authorization_confirmed: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkorderReviewRequest(RequestModel):
    decision: Literal["APPROVE", "REJECT"]
    reason: str = Field(min_length=1, max_length=1000)


class WorkorderReviseRequest(RequestModel):
    reason: str = Field(min_length=1, max_length=1000)


class InventoryCorrectionRequest(RequestModel):
    site_id: str
    new_quantity: int = Field(ge=0)
    reason_code: str = Field(default="POST_ACCEPTANCE_CORRECTION", min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=1000)
    correction_key: str | None = Field(default=None, max_length=200)


class ForecastTruthRequest(RequestModel):
    actual_inflow: int = Field(ge=0)
    actual_outflow: int = Field(ge=0)
    actual_quantity: int = Field(ge=0)
    baseline_quantity: int = Field(ge=0)
    baseline_version: str = Field(default="historical-mean-v1", min_length=1, max_length=100)
    evidence_ref: str = Field(min_length=1, max_length=500)


class CleanupRequest(RequestModel):
    replay_run_id: str = Field(min_length=1, max_length=100)
    confirm: Literal[True]
