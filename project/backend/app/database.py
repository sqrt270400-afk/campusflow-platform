import hashlib
import hmac
import secrets
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from .config import get_settings
from .utils import current_correlation_id, json_text, new_id, utc_now


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('ADM','DISP','AI','OPS','ACC','RO')),
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    capacity INTEGER NOT NULL DEFAULT 0 CHECK(capacity >= 0),
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sites (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    x REAL NOT NULL CHECK(x >= 0 AND x <= 1000),
    y REAL NOT NULL CHECK(y >= 0 AND y <= 1000),
    capacity INTEGER NOT NULL CHECK(capacity > 0),
    current_quantity INTEGER NOT NULL CHECK(current_quantity >= 0 AND current_quantity <= capacity),
    target_quantity INTEGER NOT NULL CHECK(target_quantity >= 0 AND target_quantity <= capacity),
    safety_stock INTEGER NOT NULL CHECK(safety_stock >= 0 AND safety_stock <= target_quantity),
    low_threshold INTEGER NOT NULL CHECK(low_threshold >= safety_stock AND low_threshold <= target_quantity),
    high_threshold INTEGER NOT NULL CHECK(high_threshold >= target_quantity AND high_threshold <= capacity),
    site_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ENABLED','DISABLED','MAINTENANCE')),
    quality_status TEXT NOT NULL,
    last_valid_at TEXT NOT NULL,
    demand_bias REAL NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(name, environment_kind)
);
CREATE TABLE IF NOT EXISTS routes (
    id TEXT PRIMARY KEY,
    source_site_id TEXT NOT NULL REFERENCES sites(id),
    target_site_id TEXT NOT NULL REFERENCES sites(id),
    distance_km REAL NOT NULL CHECK(distance_km > 0),
    travel_minutes INTEGER NOT NULL CHECK(travel_minutes > 0),
    cost_value REAL NOT NULL CHECK(cost_value >= 0),
    cost_unit TEXT NOT NULL,
    is_open INTEGER NOT NULL CHECK(is_open IN (0,1)),
    personnel_capacity INTEGER NOT NULL CHECK(personnel_capacity >= 0),
    vehicle_capacity INTEGER NOT NULL CHECK(vehicle_capacity >= 0),
    version INTEGER NOT NULL DEFAULT 1,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(source_site_id, target_site_id, environment_kind)
);
CREATE TABLE IF NOT EXISTS inventory_ledger (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES sites(id),
    entry_type TEXT NOT NULL,
    reference_id TEXT NOT NULL,
    before_quantity INTEGER NOT NULL CHECK(before_quantity >= 0),
    after_quantity INTEGER NOT NULL CHECK(after_quantity >= 0),
    delta INTEGER NOT NULL,
    reason_code TEXT NOT NULL,
    reason TEXT NOT NULL,
    actor_id TEXT REFERENCES users(id),
    occurred_at TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(reference_id, site_id, entry_type)
);
CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES sites(id),
    input_kind TEXT NOT NULL,
    input_ref TEXT,
    processing_method TEXT NOT NULL CHECK(processing_method IN ('MODEL','MANUAL','SIMULATED','REPLAY')),
    count INTEGER CHECK(count >= 0),
    confidence REAL CHECK(confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    quality_status TEXT NOT NULL,
    model_version TEXT,
    inference_ms INTEGER,
    observed_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    limitation TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK((quality_status = 'VALID' AND count IS NOT NULL) OR (quality_status <> 'VALID' AND count IS NULL)),
    CHECK((processing_method = 'MODEL' AND model_version IS NOT NULL AND inference_ms IS NOT NULL) OR (processing_method <> 'MODEL' AND model_version IS NULL AND inference_ms IS NULL))
);
CREATE TABLE IF NOT EXISTS ai_calibrations (
    id TEXT PRIMARY KEY,
    observation_id TEXT NOT NULL REFERENCES observations(id),
    original_count INTEGER NOT NULL CHECK(original_count >= 0),
    calibrated_count INTEGER NOT NULL CHECK(calibrated_count >= 0),
    reason_code TEXT NOT NULL,
    reason TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS forecasts (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES sites(id),
    horizon_minutes INTEGER NOT NULL CHECK(horizon_minutes IN (5,15,30)),
    predicted_inflow INTEGER NOT NULL CHECK(predicted_inflow >= 0),
    predicted_outflow INTEGER NOT NULL CHECK(predicted_outflow >= 0),
    projected_quantity INTEGER NOT NULL CHECK(projected_quantity >= 0),
    generated_at TEXT NOT NULL,
    target_at TEXT NOT NULL,
    input_snapshot_json TEXT NOT NULL,
    baseline_version TEXT NOT NULL,
    quality TEXT NOT NULL,
    explanation TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_events (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES sites(id),
    risk_type TEXT NOT NULL,
    status TEXT NOT NULL,
    occurrence_count INTEGER NOT NULL DEFAULT 1 CHECK(occurrence_count >= 1),
    suggestion_id TEXT,
    decision_snapshot_json TEXT NOT NULL,
    input_snapshot_json TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suggestions (
    id TEXT PRIMARY KEY,
    risk_event_id TEXT NOT NULL REFERENCES risk_events(id),
    site_id TEXT NOT NULL REFERENCES sites(id),
    risk_type TEXT NOT NULL,
    source_site_id TEXT NOT NULL REFERENCES sites(id),
    target_site_id TEXT NOT NULL REFERENCES sites(id),
    route_id TEXT NOT NULL REFERENCES routes(id),
    quantity INTEGER NOT NULL CHECK(quantity >= 3),
    status TEXT NOT NULL CHECK(status IN ('PENDING_REVIEW','APPROVED','COMPLETED','CANCELLED','EXPIRED')),
    reason TEXT NOT NULL,
    input_snapshot_json TEXT NOT NULL,
    constraints_json TEXT NOT NULL,
    parameter_version TEXT NOT NULL,
    parameter_status TEXT NOT NULL CHECK(parameter_status = 'PROPOSED'),
    valid_until TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workorders (
    id TEXT PRIMARY KEY,
    suggestion_id TEXT UNIQUE REFERENCES suggestions(id),
    workorder_type TEXT NOT NULL CHECK(workorder_type IN ('BIKE_TRANSFER','BUS_CAPACITY_REVIEW','INVENTORY_CORRECTION','DEVICE_REVIEW')),
    source_site_id TEXT REFERENCES sites(id),
    target_site_id TEXT REFERENCES sites(id),
    route_id TEXT REFERENCES routes(id),
    suggested_quantity INTEGER NOT NULL CHECK(suggested_quantity >= 0),
    status TEXT NOT NULL CHECK(status IN ('PENDING_REVIEW','PENDING_ASSIGNMENT','PENDING_ACCEPTANCE','IN_PROGRESS','PENDING_VERIFICATION','COMPLETED','CANCELLED','REJECTED')),
    assigned_to TEXT REFERENCES users(id),
    executor_id TEXT REFERENCES users(id),
    cancel_reason TEXT,
    in_transit_disposition TEXT,
    source_run_id TEXT DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workorder_history (
    id TEXT PRIMARY KEY,
    workorder_id TEXT NOT NULL REFERENCES workorders(id),
    from_status TEXT,
    to_status TEXT NOT NULL,
    action TEXT NOT NULL,
    actor_id TEXT REFERENCES users(id),
    reason TEXT NOT NULL,
    result TEXT NOT NULL,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    workorder_id TEXT NOT NULL REFERENCES workorders(id),
    version INTEGER NOT NULL CHECK(version >= 1),
    actual_quantity INTEGER NOT NULL CHECK(actual_quantity >= 0),
    note TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    submitted_by TEXT NOT NULL REFERENCES users(id),
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(workorder_id, version)
);
CREATE TABLE IF NOT EXISTS submission_attachments (
    id TEXT PRIMARY KEY,
    submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    content BLOB
);
CREATE INDEX IF NOT EXISTS idx_submission_attachments_submission ON submission_attachments(submission_id);
CREATE INDEX IF NOT EXISTS idx_submission_attachments_expiry ON submission_attachments(expires_at) WHERE content IS NOT NULL;
CREATE TABLE IF NOT EXISTS acceptances (
    id TEXT PRIMARY KEY,
    acceptance_key TEXT NOT NULL UNIQUE,
    workorder_id TEXT NOT NULL REFERENCES workorders(id),
    submission_id TEXT NOT NULL REFERENCES submissions(id),
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE','RETURN')),
    actual_quantity INTEGER NOT NULL CHECK(actual_quantity >= 0),
    note TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    accepted_by TEXT NOT NULL REFERENCES users(id),
    executor_id TEXT NOT NULL REFERENCES users(id),
    snapshot_json TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor_id TEXT REFERENCES users(id),
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT,
    previous_state TEXT,
    result TEXT NOT NULL,
    reason TEXT NOT NULL,
    details_json TEXT NOT NULL,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS simulation_cases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    events_json TEXT NOT NULL,
    expected_assertions_json TEXT NOT NULL,
    speed REAL NOT NULL CHECK(speed > 0),
    random_seed INTEGER NOT NULL,
    rules_version TEXT NOT NULL,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS simulation_events (
    id TEXT PRIMARY KEY,
    case_id TEXT REFERENCES simulation_cases(id),
    event_type TEXT NOT NULL,
    site_id TEXT REFERENCES sites(id),
    route_id TEXT REFERENCES routes(id),
    payload_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    sequence_no INTEGER NOT NULL DEFAULT 1,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bus_assessments (
    id TEXT PRIMARY KEY,
    risk_event_id TEXT NOT NULL UNIQUE REFERENCES risk_events(id),
    workorder_id TEXT NOT NULL UNIQUE REFERENCES workorders(id),
    site_id TEXT NOT NULL REFERENCES sites(id),
    input_snapshot_json TEXT NOT NULL,
    passenger_count INTEGER NOT NULL CHECK(passenger_count >= 0),
    vehicle_capacity INTEGER NOT NULL CHECK(vehicle_capacity > 0),
    trips INTEGER NOT NULL CHECK(trips > 0),
    pressure_ratio REAL NOT NULL CHECK(pressure_ratio >= 0),
    recommendation TEXT NOT NULL,
    parameter_status TEXT NOT NULL CHECK(parameter_status = 'PROPOSED'),
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workorder_revisions (
    id TEXT PRIMARY KEY,
    workorder_id TEXT NOT NULL REFERENCES workorders(id),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    snapshot_json TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(workorder_id, revision)
);
CREATE TABLE IF NOT EXISTS inventory_corrections (
    id TEXT PRIMARY KEY,
    correction_key TEXT NOT NULL UNIQUE,
    workorder_id TEXT NOT NULL REFERENCES workorders(id),
    acceptance_id TEXT NOT NULL REFERENCES acceptances(id),
    site_id TEXT NOT NULL REFERENCES sites(id),
    ledger_id TEXT NOT NULL UNIQUE REFERENCES inventory_ledger(id),
    reason_code TEXT NOT NULL,
    reason TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS forecast_truth (
    id TEXT PRIMARY KEY,
    forecast_id TEXT NOT NULL UNIQUE REFERENCES forecasts(id),
    actual_inflow INTEGER NOT NULL CHECK(actual_inflow >= 0),
    actual_outflow INTEGER NOT NULL CHECK(actual_outflow >= 0),
    actual_quantity INTEGER NOT NULL CHECK(actual_quantity >= 0),
    baseline_quantity INTEGER NOT NULL CHECK(baseline_quantity >= 0),
    baseline_version TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS replay_runs (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES simulation_cases(id),
    status TEXT NOT NULL CHECK(status IN ('RUNNING','COMPLETED','FAILED','CLEANED')),
    site_snapshot_json TEXT NOT NULL,
    route_snapshot_json TEXT NOT NULL,
    speed REAL NOT NULL CHECK(speed > 0),
    random_seed INTEGER NOT NULL,
    rules_version TEXT NOT NULL,
    source_label TEXT NOT NULL CHECK(source_label = 'REPLAY'),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS cleanup_records (
    id TEXT PRIMARY KEY,
    replay_run_id TEXT NOT NULL UNIQUE REFERENCES replay_runs(id),
    plan_json TEXT NOT NULL,
    deleted_counts_json TEXT NOT NULL,
    retained_audit_count INTEGER NOT NULL CHECK(retained_audit_count >= 0),
    evidence_checksum TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    source_label TEXT NOT NULL CHECK(source_label = 'REPLAY'),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auto_dispatch_runs (
    id TEXT PRIMARY KEY,
    request_key TEXT NOT NULL,
    requested_by TEXT NOT NULL REFERENCES users(id),
    source_site_id TEXT NOT NULL REFERENCES sites(id),
    target_site_id TEXT NOT NULL REFERENCES sites(id),
    planned_quantity INTEGER NOT NULL CHECK(planned_quantity > 0),
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('QUEUED','ANALYZING','ADVICE_READY','WORKORDER_CREATED','ASSIGNED','EXECUTING','SUBMITTED','COMPLETED','FAILED')),
    source_label TEXT NOT NULL CHECK(source_label = 'SIMULATED'),
    workorder_id TEXT UNIQUE REFERENCES workorders(id),
    operator_id TEXT NOT NULL REFERENCES users(id),
    acceptor_id TEXT NOT NULL REFERENCES users(id),
    submission_id TEXT,
    advice_text TEXT,
    advice_model TEXT,
    advice_snapshot_at TEXT,
    error_code TEXT,
    error_message TEXT,
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS auto_dispatch_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES auto_dispatch_runs(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uuid TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT 'default',
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    unit TEXT NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('PROPOSED','APPROVED','MEASURED')),
    scope TEXT NOT NULL,
    source_label TEXT NOT NULL CHECK(source_label IN ('REAL','SIMULATED','REPLAY')),
    environment_kind TEXT NOT NULL CHECK(environment_kind IN ('DEV','TEST','PROD')),
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_auto_dispatch_request ON auto_dispatch_runs(requested_by, request_key);
CREATE INDEX IF NOT EXISTS ix_auto_dispatch_status ON auto_dispatch_runs(status, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_suggestions_active ON suggestions(site_id, risk_type, source_run_id) WHERE status IN ('PENDING_REVIEW','APPROVED');
CREATE UNIQUE INDEX IF NOT EXISTS ux_acceptance_approve ON acceptances(workorder_id, submission_id) WHERE decision = 'APPROVE';
CREATE INDEX IF NOT EXISTS ix_ledger_site ON inventory_ledger(site_id, created_at);
CREATE INDEX IF NOT EXISTS ix_ledger_history ON inventory_ledger(site_id, environment_kind, occurred_at);
CREATE INDEX IF NOT EXISTS ix_observations_site ON observations(site_id, created_at);
CREATE INDEX IF NOT EXISTS ix_risk_site ON risk_events(site_id, created_at);
CREATE INDEX IF NOT EXISTS ix_workorders_assigned ON workorders(assigned_to, status);
CREATE INDEX IF NOT EXISTS ix_outbox_created ON outbox(id, created_at);
CREATE INDEX IF NOT EXISTS ix_bus_assessments_run ON bus_assessments(source_run_id);
CREATE INDEX IF NOT EXISTS ix_revisions_workorder ON workorder_revisions(workorder_id, revision);
CREATE INDEX IF NOT EXISTS ix_corrections_workorder ON inventory_corrections(workorder_id, created_at);
CREATE INDEX IF NOT EXISTS ix_forecast_truth_created ON forecast_truth(created_at);
CREATE INDEX IF NOT EXISTS ix_forecast_site_environment_batch ON forecasts(site_id, environment_kind, generated_at);
CREATE INDEX IF NOT EXISTS ix_replay_runs_case ON replay_runs(case_id, created_at);
"""


DEMO_ACCOUNTS = [
    ("USR-ADM", "admin", "系统管理员", "ADM", 0),
    ("USR-DISP", "dispatcher", "交通调度员", "DISP", 0),
    ("USR-AI", "algorithm", "算法数据管理员", "AI", 0),
    ("USR-OPS", "operator", "站点运维人员", "OPS", 20),
    ("USR-OPS-AUTO", "auto_operator", "模拟自动执行员", "OPS", 1000),
    ("USR-ACC", "acceptor", "值班验收人员", "ACC", 0),
    ("USR-RO", "viewer", "监督审计员", "RO", 0),
]


SITE_SEEDS = [
    ("SITE-01", "教学区北门", 120, 160, 620, 320, 300, 60, 150, 520, 1.2),
    ("SITE-02", "教学区南门", 240, 180, 720, 620, 360, 70, 180, 540, 0.6),
    ("SITE-03", "图书馆", 370, 150, 900, 760, 450, 90, 230, 800, -0.4),
    ("SITE-04", "学生宿舍东区", 520, 210, 560, 280, 280, 55, 140, 460, -1.0),
    ("SITE-05", "学生宿舍西区", 650, 180, 720, 620, 360, 70, 180, 640, -0.8),
    ("SITE-06", "体育中心", 180, 390, 680, 480, 340, 65, 170, 600, 0.5),
    ("SITE-07", "实验楼", 390, 370, 780, 669, 390, 75, 195, 700, 0.9),
    ("SITE-08", "校园巴士枢纽", 610, 390, 720, 620, 360, 70, 180, 640, -0.2),
]


SETTING_SEEDS = [
    ("dispatch.consecutive_k", 3, "次", "dispatch-v1", "调度连续触发"),
    ("dispatch.minimum_quantity", 3, "辆", "dispatch-v1", "最小调拨数量"),
    ("dispatch.duration_minutes", 0, "分钟", "dispatch-v1", "风险持续时间"),
    ("dispatch.cooldown_minutes", 30, "分钟", "dispatch-v1", "同源冷却"),
    ("dispatch.max_task_quantity", 12, "辆", "resource-v1", "人员车辆任务上限"),
    ("dispatch.suggestion_valid_minutes", 30, "分钟", "dispatch-v1", "建议有效期"),
    ("dispatch.route_travel_weight", 1.0, "权重", "dispatch-v1", "路线时间权重"),
    ("dispatch.route_distance_weight", 0.0, "权重", "dispatch-v1", "路线距离权重"),
    ("dispatch.route_cost_weight", 0.0, "权重", "dispatch-v1", "路线成本权重"),
    ("dispatch.auto_approve", False, "布尔", "dispatch-v1", "自动派单禁用"),
    ("forecast.recent_window_size", 5, "条", "forecast-v1", "近期库存样本窗口"),
    ("forecast.sensitivity", 1.0, "系数", "forecast-v1", "预测规则灵敏度"),
    ("forecast.baseline_version", "aggregate-rule-v1", "版本", "forecast-v1", "聚合规则基线"),
]


CASE_SEEDS = [
    (
        "RPL-PRE-CLASS",
        "课前潮汐",
        "教学区北门低库存连续触发并形成待审核建议",
        [
            {"event_type": "INVENTORY_SET", "site_id": "SITE-01", "quantity": 4},
            {"event_type": "EVALUATE", "site_id": "SITE-01"},
            {"event_type": "EVALUATE", "site_id": "SITE-01"},
            {"event_type": "EVALUATE", "site_id": "SITE-01"},
        ],
        ["事件顺序固定", "派生物来源为REPLAY", "最多生成一个有效建议"],
        101,
    ),
    (
        "RPL-POST-CLASS",
        "课后潮汐",
        "教学区南门堆积连续触发并校验来源安全库存",
        [
            {"event_type": "INVENTORY_SET", "site_id": "SITE-02", "quantity": 46},
            {"event_type": "EVALUATE", "site_id": "SITE-02"},
            {"event_type": "EVALUATE", "site_id": "SITE-02"},
            {"event_type": "EVALUATE", "site_id": "SITE-02"},
        ],
        ["事件顺序固定", "派生物来源为REPLAY", "目标站点不超过容量"],
        202,
    ),
    (
        "RPL-SINGLE-STATION",
        "单站堆积",
        "图书馆单站堆积连续触发并校验路线与资源",
        [
            {"event_type": "INVENTORY_SET", "site_id": "SITE-03", "quantity": 55},
            {"event_type": "EVALUATE", "site_id": "SITE-03"},
            {"event_type": "EVALUATE", "site_id": "SITE-03"},
            {"event_type": "EVALUATE", "site_id": "SITE-03"},
        ],
        ["事件顺序固定", "派生物来源为REPLAY", "调出不破安全库存"],
        303,
    ),
]


def connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.database_path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def transaction(immediate: bool = True) -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_one(sql: str, parameters: tuple[Any, ...] = ()) -> sqlite3.Row | None:
    conn = connect()
    try:
        return conn.execute(sql, parameters).fetchone()
    finally:
        conn.close()


def fetch_all(sql: str, parameters: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    conn = connect()
    try:
        return conn.execute(sql, parameters).fetchall()
    finally:
        conn.close()


def append_audit(
    conn: sqlite3.Connection,
    actor: dict[str, Any] | None,
    action: str,
    object_type: str,
    object_id: str | None,
    result: str = "SUCCESS",
    reason: str = "",
    source_label: str | None = None,
    correlation_id: str | None = None,
    previous_state: str | None = None,
    details: dict[str, Any] | None = None,
) -> str:
    settings = get_settings()
    audit_id = new_id("AUD")
    conn.execute(
        """INSERT INTO audit_logs(id,actor_id,actor_role,action,object_type,object_id,previous_state,result,reason,details_json,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            audit_id,
            actor.get("id") if actor else None,
            actor.get("role", "SYSTEM") if actor else "SYSTEM",
            action,
            object_type,
            object_id,
            previous_state,
            result,
            reason,
            json_text(details or {}),
            source_label or (actor.get("source_label") if actor else None) or "REAL",
            settings.environment_kind,
            correlation_id or current_correlation_id(),
            utc_now(),
        ),
    )
    return audit_id


def append_outbox(
    conn: sqlite3.Connection,
    event_type: str,
    payload: dict[str, Any],
    source_label: str,
    correlation_id: str | None = None,
    source_run_id: str = "default",
) -> str:
    settings = get_settings()
    event_uuid = new_id("EVT")
    conn.execute(
        """INSERT INTO outbox(event_uuid,event_type,payload_json,source_run_id,source_label,environment_kind,correlation_id,created_at)
        VALUES(?,?,?,?,?,?,?,?)""",
        (
            event_uuid,
            event_type,
            json_text(payload),
            source_run_id,
            source_label,
            settings.environment_kind,
            correlation_id or current_correlation_id(),
            utc_now(),
        ),
    )
    return event_uuid


def record_security_failure(
    actor: dict[str, Any] | None,
    action: str,
    object_type: str,
    object_id: str | None,
    reason: str,
    correlation_id: str,
    details: dict[str, Any] | None = None,
) -> None:
    try:
        with transaction() as conn:
            append_audit(
                conn,
                actor,
                action,
                object_type,
                object_id,
                result="DENIED",
                reason=reason,
                source_label="SIMULATED" if get_settings().environment_kind != "PROD" else "REAL",
                correlation_id=correlation_id,
                details=details,
            )
    except sqlite3.Error:
        return


def _seed_password(password: str, iterations: int) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def initialize_database() -> None:
    settings = get_settings()
    conn = connect()
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()
    with transaction() as conn:
        now = utc_now()
        seed_source = "REAL" if settings.environment_kind == "PROD" else "SIMULATED"
        for key, value, unit, version, scope in SETTING_SEEDS:
            conn.execute(
                """INSERT OR IGNORE INTO settings(key,value_json,unit,version,status,scope,source_label,environment_kind,correlation_id,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (key, json_text(value), unit, version, "PROPOSED", scope, seed_source, settings.environment_kind, f"seed-{settings.environment_kind}", now, now),
            )
        if settings.environment_kind == "PROD":
            continue_seed = False
        else:
            continue_seed = True
        if continue_seed:
            demo_ids = tuple(item[0] for item in DEMO_ACCOUNTS)
            placeholders = ",".join("?" for _ in demo_ids)
            existing_demo_accounts = conn.execute(f"SELECT COUNT(*) AS value FROM users WHERE id IN ({placeholders})", demo_ids).fetchone()["value"]
            if existing_demo_accounts < len(DEMO_ACCOUNTS) and not settings.demo_password:
                raise RuntimeError("首次初始化演示账号前必须通过 CF_DEMO_PASSWORD 注入不少于 12 个字符的演示密码")
            for user_id, username, display_name, role, capacity in DEMO_ACCOUNTS:
                if conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
                    continue
                conn.execute(
                    """INSERT INTO users(id,username,display_name,role,password_hash,active,capacity,source_label,environment_kind,correlation_id,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (user_id, username, display_name, role, _seed_password(settings.demo_password, settings.pbkdf2_iterations), 1, capacity, "SIMULATED", settings.environment_kind, f"seed-{settings.environment_kind}", now),
                )
            for site in SITE_SEEDS:
                site_id, name, x, y, capacity, current, target, safety, low, high, bias = site
                conn.execute(
                    """INSERT OR IGNORE INTO sites(id,name,x,y,capacity,current_quantity,target_quantity,safety_stock,low_threshold,high_threshold,site_type,status,quality_status,last_valid_at,demand_bias,version,source_label,environment_kind,correlation_id,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (site_id, name, x, y, capacity, current, target, safety, low, high, "FIXED", "ENABLED", "VALID", now, bias, 1, "SIMULATED", settings.environment_kind, f"seed-{settings.environment_kind}", now),
                )
                conn.execute(
                    """INSERT OR IGNORE INTO inventory_ledger(id,site_id,entry_type,reference_id,before_quantity,after_quantity,delta,reason_code,reason,actor_id,occurred_at,source_run_id,source_label,environment_kind,correlation_id,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (f"LED-SEED-{site_id}", site_id, "SEED", f"SEED-{site_id}", 0, current, current, "DEMO_BOOTSTRAP", "虚拟站点幂等初始化", "USR-ADM", now, "default", "SIMULATED", settings.environment_kind, f"seed-{settings.environment_kind}", now),
                )
            route_pairs = [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (1, 8), (2, 7), (3, 6)]
            for left, right in route_pairs:
                for source_no, target_no in ((left, right), (right, left)):
                    source_id = f"SITE-{source_no:02d}"
                    target_id = f"SITE-{target_no:02d}"
                    route_id = f"ROUTE-{source_no:02d}-{target_no:02d}"
                    distance = round(0.35 + abs(source_no - target_no) * 0.12, 2)
                    minutes = 4 + abs(source_no - target_no) * 2
                    conn.execute(
                        """INSERT OR IGNORE INTO routes(id,source_site_id,target_site_id,distance_km,travel_minutes,cost_value,cost_unit,is_open,personnel_capacity,vehicle_capacity,version,source_label,environment_kind,correlation_id,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (route_id, source_id, target_id, distance, minutes, distance * 2, "SIMULATED_COST_UNIT", 1, 16, 16, 1, "SIMULATED", settings.environment_kind, f"seed-{settings.environment_kind}", now),
                    )
            for case_id, name, description, events, assertions, random_seed in CASE_SEEDS:
                conn.execute(
                    """INSERT OR IGNORE INTO simulation_cases(id,name,description,events_json,expected_assertions_json,speed,random_seed,rules_version,source_label,environment_kind,correlation_id,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (case_id, name, description, json_text(events), json_text(assertions), 1.0, random_seed, "dispatch-v1", "SIMULATED", settings.environment_kind, f"seed-{settings.environment_kind}", now),
                )
            marker = conn.execute("SELECT value_json FROM settings WHERE key='system.seed_completed'").fetchone()
            if marker is None:
                append_audit(conn, {"id": "USR-ADM", "role": "ADM", "source_label": "SIMULATED"}, "INITIALIZE", "SYSTEM", settings.environment_kind, source_label="SIMULATED", correlation_id=f"seed-{settings.environment_kind}", details={"sites": 8, "accounts": 6, "cases": 3})
                conn.execute(
                    """INSERT INTO settings(key,value_json,unit,version,status,scope,source_label,environment_kind,correlation_id,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    ("system.seed_completed", json_text(True), "布尔", "seed-v1", "PROPOSED", "幂等种子标记", "SIMULATED", settings.environment_kind, f"seed-{settings.environment_kind}", now, now),
                )
