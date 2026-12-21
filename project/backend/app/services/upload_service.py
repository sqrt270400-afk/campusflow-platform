import base64
import binascii
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from fastapi.responses import FileResponse

from ..config import BACKEND_DIR, get_settings, require_model_weights
from ..model_runner import RESULT_PREFIX
from ..schemas import ObservationCreateRequest, ProcessingMethod, QualityStatus, VisionUploadRequest
from ..database import fetch_one
from ..utils import AppError, json_value, new_id
from .vision_service import create_observation


IMAGE_TYPES = {
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
}


def observation_image(observation_id: str) -> FileResponse:
    settings = get_settings()
    row = fetch_one("SELECT input_ref,metadata_json FROM observations WHERE id=? AND environment_kind=? AND input_kind='IMAGE'",
                    (observation_id, settings.environment_kind))
    if row is not None:
        upload = json_value(row["metadata_json"], {}).get("upload", {})
        upload_id = row["input_ref"] or ""
        if isinstance(upload, dict) and upload.get("upload_id") == upload_id and re.fullmatch(r"UPL-[a-f0-9]{32}", upload_id):
            for suffix, types in IMAGE_TYPES.items():
                path = settings.upload_dir / f"{upload_id}{suffix}"
                if path.is_file() and not path.is_symlink():
                    return FileResponse(path, media_type=next(iter(types)), headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
    raise AppError(404, "OBSERVATION_IMAGE_UNAVAILABLE", "此观测没有可查看的授权图片")
VIDEO_TYPES = {
    ".mp4": {"video/mp4"},
    ".mov": {"video/quicktime", "video/mp4"},
}


def _extension(filename: str) -> str:
    if Path(filename).name != filename or filename in {".", ".."}:
        raise AppError(422, "UPLOAD_FILENAME_INVALID", "文件名不能包含目录或特殊路径")
    return Path(filename).suffix.lower()


def _validate_content(payload: VisionUploadRequest, content: bytes) -> str:
    extension = _extension(payload.filename)
    if payload.input_kind == "IMAGE":
        allowed = IMAGE_TYPES
    else:
        allowed = VIDEO_TYPES
    if extension not in allowed or payload.content_type.lower() not in allowed[extension]:
        raise AppError(422, "UPLOAD_TYPE_FORBIDDEN", "文件扩展名或声明类型不在授权范围内")
    if not content:
        raise AppError(422, "UPLOAD_EMPTY", "上传内容不能为空")
    if len(content) > get_settings().upload_max_bytes:
        raise AppError(413, "UPLOAD_TOO_LARGE", "上传文件超过当前环境大小上限", {"max_bytes": get_settings().upload_max_bytes})
    if extension in {".jpg", ".jpeg"} and not (content.startswith(b"\xff\xd8\xff") and content.endswith(b"\xff\xd9")):
        raise AppError(422, "UPLOAD_CONTENT_MISMATCH", "JPEG 实际内容校验失败")
    if extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AppError(422, "UPLOAD_CONTENT_MISMATCH", "PNG 实际内容校验失败")
    if extension in VIDEO_TYPES and (len(content) < 12 or content[4:8] != b"ftyp"):
        raise AppError(422, "UPLOAD_CONTENT_MISMATCH", "录制视频实际内容校验失败")
    return extension


def _decode(payload: VisionUploadRequest) -> bytes:
    encoded = payload.content_base64.strip()
    if encoded.startswith("data:"):
        _, separator, encoded = encoded.partition(",")
        if not separator:
            raise AppError(422, "UPLOAD_ENCODING_INVALID", "Base64 数据地址格式无效")
    if len(encoded) > (get_settings().upload_max_bytes * 2 + 16):
        raise AppError(413, "UPLOAD_TOO_LARGE", "上传编码内容超过当前环境大小上限")
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AppError(422, "UPLOAD_ENCODING_INVALID", "上传内容不是有效 Base64") from exc


def _run_model(image_path: Path) -> dict[str, Any]:
    settings = get_settings()
    weights = require_model_weights(settings)
    command = [
        sys.executable,
        "-m",
        "app.model_runner",
        "--weights",
        str(weights),
        "--image",
        str(image_path),
        "--confidence",
        str(settings.model_confidence),
    ]
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=settings.model_timeout_seconds,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AppError(504, "MODEL_INFERENCE_TIMEOUT", "本地模型推理超时，未生成观测或库存副作用") from exc
    except OSError as exc:
        raise AppError(503, "MODEL_PROVIDER_UNAVAILABLE", "本地模型进程无法启动") from exc
    if completed.returncode != 0:
        raise AppError(503, "MODEL_INFERENCE_FAILED", "本地模型推理失败，未生成观测或库存副作用", {"return_code": completed.returncode})
    result: dict[str, Any] | None = None
    for line in completed.stdout.splitlines():
        if line.startswith(RESULT_PREFIX):
            try:
                candidate = json.loads(line[len(RESULT_PREFIX):])
            except json.JSONDecodeError as exc:
                raise AppError(502, "MODEL_OUTPUT_INVALID", "本地模型输出不是有效 JSON") from exc
            if isinstance(candidate, dict):
                result = candidate
    if result is None:
        raise AppError(502, "MODEL_OUTPUT_INVALID", "本地模型未返回受控结果")
    result["provider_elapsed_ms"] = max(0, round((time.perf_counter() - started) * 1000))
    confidence = result.get("confidence")
    try:
        if confidence is not None and not isinstance(confidence, (int, float)):
            raise ValueError("置信度不是数值")
        if confidence is not None and float(confidence) < settings.model_confidence:
            result["quality_status"] = QualityStatus.LOW_CONFIDENCE.value
    except (TypeError, ValueError) as exc:
        raise AppError(502, "MODEL_OUTPUT_INVALID", "本地模型置信度输出无效") from exc
    return result


def upload_observation(payload: VisionUploadRequest, actor: dict[str, Any], correlation_id: str) -> dict[str, Any]:
    if not payload.authorization_confirmed:
        raise AppError(403, "UPLOAD_AUTHORIZATION_REQUIRED", "必须确认上传素材已获授权且符合最小化、脱敏要求")
    if payload.processing_method == ProcessingMethod.MODEL and payload.input_kind != "IMAGE":
        raise AppError(422, "MODEL_FRAME_REQUIRED", "真实模型入口要求上传授权图片或从录制视频抽取的单帧")
    content = _decode(payload)
    extension = _validate_content(payload, content)
    settings = get_settings()
    upload_id = new_id("UPL")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    destination = settings.upload_dir / f"{upload_id}{extension}"
    verified_model: dict[str, Any] | None = None
    try:
        destination.write_bytes(content)
        if payload.processing_method == ProcessingMethod.MODEL:
            verified_model = _run_model(destination)
        metadata = dict(payload.metadata)
        metadata["upload"] = {
            "upload_id": upload_id,
            "original_filename": payload.filename,
            "content_type": payload.content_type,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "authorization_confirmed": True,
        }
        observation_payload = ObservationCreateRequest(
            site_id=payload.site_id,
            processing_method=payload.processing_method,
            source_label=payload.source_label,
            input_kind=payload.input_kind,
            input_ref=upload_id,
            count=payload.count,
            quality_status=payload.quality_status,
            observed_at=payload.observed_at,
            metadata=metadata,
        )
        result = create_observation(observation_payload, actor, correlation_id, verified_model_result=verified_model)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    result["upload"] = metadata["upload"]
    result["retained"] = True
    return result
