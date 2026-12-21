import os
from dataclasses import dataclass
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


def _load_env_file() -> None:
    env_path = PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key or key in os.environ:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[key] = value


def _resolve_project_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


@dataclass(frozen=True)
class Settings:
    environment_kind: str
    database_path: Path
    cors_origins: tuple[str, ...]
    session_hours: int
    pbkdf2_iterations: int
    model_provider_enabled: bool
    model_asset_reviewed: bool
    model_weights_path: Path | None
    model_timeout_seconds: int
    model_confidence: float
    upload_dir: Path
    upload_max_bytes: int
    demo_password: str | None

    @property
    def simulation_write_enabled(self) -> bool:
        return self.environment_kind in {"DEV", "TEST"}


def require_model_weights(settings: Settings) -> Path:
    from .utils import AppError

    if not settings.model_provider_enabled or not settings.model_asset_reviewed:
        raise AppError(503, "MODEL_PROVIDER_BLOCKED", "真实模型未启用或资产复核未确认", {"real_model_executed": False})
    if settings.model_weights_path is None or not settings.model_weights_path.is_file():
        raise AppError(503, "MODEL_WEIGHTS_UNAVAILABLE", "真实模型权重不可用", {"real_model_executed": False})
    return settings.model_weights_path


def get_settings() -> Settings:
    _load_env_file()
    environment_kind = os.getenv("CF_ENVIRONMENT", "DEV").strip().upper()
    if environment_kind not in {"DEV", "TEST", "PROD"}:
        raise RuntimeError("CF_ENVIRONMENT 必须为 DEV、TEST 或 PROD")
    default_path = BACKEND_DIR / "data" / f"campusflow_{environment_kind.lower()}.db"
    database_path = Path(os.getenv("CF_DATABASE_PATH", str(default_path))).expanduser().resolve()
    origins = tuple(
        item.strip()
        for item in os.getenv(
            "CF_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if item.strip()
    )
    session_hours = int(os.getenv("CF_SESSION_HOURS", "8"))
    pbkdf2_iterations = int(os.getenv("CF_PBKDF2_ITERATIONS", "200000"))
    if session_hours < 1 or session_hours > 168 or pbkdf2_iterations < 100000 or pbkdf2_iterations > 2_000_000:
        raise RuntimeError("会话时长或 PBKDF2 迭代次数超出允许范围")
    demo_password = os.getenv("CF_DEMO_PASSWORD") or None
    if demo_password is not None and len(demo_password) < 12:
        raise RuntimeError("演示密码必须由环境注入且长度不少于 12 个字符")
    model_provider_enabled = os.getenv("CF_MODEL_PROVIDER_ENABLED", "false").lower() == "true"
    model_asset_reviewed = os.getenv("CF_MODEL_ASSET_REVIEWED", "false").lower() == "true"
    weights_value = os.getenv("CF_MODEL_WEIGHTS_PATH", "").strip()
    model_weights_path = _resolve_project_path(weights_value) if weights_value else None
    model_timeout_seconds = int(os.getenv("CF_MODEL_TIMEOUT_SECONDS", "60"))
    model_confidence = float(os.getenv("CF_MODEL_CONFIDENCE", "0.18"))
    upload_dir = Path(os.getenv("CF_UPLOAD_DIR", str(BACKEND_DIR / "data" / "uploads" / environment_kind.lower()))).expanduser().resolve()
    upload_max_bytes = int(os.getenv("CF_UPLOAD_MAX_BYTES", str(20 * 1024 * 1024)))
    if not 1 <= model_timeout_seconds <= 120:
        raise RuntimeError("模型推理超时必须位于 1～120 秒")
    if not 0 <= model_confidence <= 1:
        raise RuntimeError("模型置信度阈值必须位于 0～1")
    if not 1024 <= upload_max_bytes <= 50 * 1024 * 1024:
        raise RuntimeError("上传大小上限必须位于 1KB～50MB")
    return Settings(
        environment_kind=environment_kind,
        database_path=database_path,
        cors_origins=origins,
        session_hours=session_hours,
        pbkdf2_iterations=pbkdf2_iterations,
        model_provider_enabled=model_provider_enabled,
        model_asset_reviewed=model_asset_reviewed,
        model_weights_path=model_weights_path,
        model_timeout_seconds=model_timeout_seconds,
        model_confidence=model_confidence,
        upload_dir=upload_dir,
        upload_max_bytes=upload_max_bytes,
        demo_password=demo_password,
    )
