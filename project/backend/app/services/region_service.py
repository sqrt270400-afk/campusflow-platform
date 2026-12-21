import atexit
import base64
import hashlib
import math
import re
import threading
import time
import uuid
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from fastapi.responses import FileResponse
from PIL import Image

from ..config import BACKEND_DIR, get_settings, require_model_weights
from ..model_worker import (
    ModelWorker,
    ModelWorkerCrashed,
    ModelWorkerError,
    ModelWorkerInferenceError,
    ModelWorkerProtocolError,
    ModelWorkerTimeout,
    ModelWorkerUnavailable,
)
from ..utils import AppError
from .demo_data_service import get_snapshot
from .demo_data_validator import VIDEO_NAME_PATTERN


PROJECT_ROOT = BACKEND_DIR.parent
IMAGE_DIR = PROJECT_ROOT / "images"
VIDEO_DIR = PROJECT_ROOT / "video"
MAP_DIR = PROJECT_ROOT / "map"
SAMPLE_VIDEO_NAMES = ("monitor.mp4", "1.mp4")
RegionFrameOrigin = Literal["upload", "video", "sample-video"]
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
REGION_UPLOAD_TYPES = {"image/jpeg": ("JPEG", ".jpg"), "image/png": ("PNG", ".png"), "image/webp": ("WEBP", ".webp")}
RESULT_FILENAME_PATTERN = re.compile(r"^[0-9a-f]{32}\.jpg$")
REGION_RULE_VERSION = "region-rules-v1"
LOW_CONFIDENCE_THRESHOLD = 0.5
COMFORT_USAGE_RATIO = 0.7
RECOGNITION_CACHE_LIMIT = 24
_model_worker = ModelWorker()
atexit.register(_model_worker.close)
_recognition_cache_lock = threading.Lock()
_recognition_cache: dict[str, dict[str, Any]] = {}
_analysis_lock = threading.Lock()
_analysis_records: dict[str, tuple[float, str | None, dict[str, Any]]] = {}
_recognition_slots = threading.BoundedSemaphore(6)
_region_locks = tuple(threading.Lock() for _ in range(32))


def _file_fingerprint(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def _result_dir() -> Path:
    return get_settings().upload_dir / "region_results"


def _recognition_fingerprint(image: Path, weights: Path, confidence: float, site_id: str | None, capacity: int | None) -> tuple[Any, ...]:
    return (image, *_file_fingerprint(image), weights, *_file_fingerprint(weights), confidence, site_id, capacity, REGION_RULE_VERSION)


def _cached_recognition(region_id: str, fingerprint: tuple[Any, ...]) -> dict[str, Any] | None:

    with _recognition_cache_lock:
        entry = _recognition_cache.get(region_id)
        if entry is None or entry.get("fingerprint") != fingerprint:
            return None
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            return None
        annotated_name = str(payload.get("annotated_image_url", "")).rsplit("/", 1)[-1]
        if not RESULT_FILENAME_PATTERN.fullmatch(annotated_name) or not (_result_dir() / annotated_name).is_file():
            return None
        _recognition_cache[region_id] = _recognition_cache.pop(region_id)
        return {**payload, "cache_hit": True, "timings_ms": {}}


def _store_recognition(region_id: str, fingerprint: tuple[Any, ...], payload: dict[str, Any]) -> None:
    with _recognition_cache_lock:
        _recognition_cache.pop(region_id, None)
        _recognition_cache[region_id] = {"fingerprint": fingerprint, "payload": payload}
        while len(_recognition_cache) > RECOGNITION_CACHE_LIMIT:
            _recognition_cache.pop(next(iter(_recognition_cache)))
        try:
            protected = {entry["payload"]["annotated_image_url"].rsplit("/", 1)[-1] for entry in _recognition_cache.values()}
            files = sorted((path for path in _result_dir().iterdir() if RESULT_FILENAME_PATTERN.fullmatch(path.name) and path.name not in protected), key=lambda path: path.stat().st_mtime_ns, reverse=True)
            for path in files[RECOGNITION_CACHE_LIMIT:]:
                if time.time() - path.stat().st_mtime > 120:
                    _discard_result(path)
        except OSError:
            pass


def _regions_from_snapshot(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    configured = snapshot.get("regions", [])
    if not isinstance(configured, list):
        raise AppError(500, "DEMO_DATA_INVALID", "data/regions.json 必须是数组")
    regions: dict[str, dict[str, Any]] = {}
    for item in configured:
        if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key] for key in ("id", "name")):
            raise AppError(500, "DEMO_DATA_INVALID", "每个区域必须配置 id 和 name")
        image_name = item.get("image_name")
        if (image_name is not None and (not isinstance(image_name, str) or not _safe_image_name(image_name))) or not re.fullmatch(r"[a-zA-Z0-9_-]+", item["id"]):
            raise AppError(500, "DEMO_DATA_INVALID", "区域必须使用有效 ID 和 images 目录中的图片文件名")
        if item["id"] in regions:
            raise AppError(500, "DEMO_DATA_INVALID", f"区域 ID 重复：{item['id']}")
        regions[item["id"]] = item
    return regions


def _regions() -> dict[str, dict[str, Any]]:
    return _regions_from_snapshot(get_snapshot())


def _region(region_id: str) -> dict[str, Any]:
    region = _regions().get(region_id)
    if region is None:
        raise AppError(404, "REGION_NOT_FOUND", "区域不存在")
    return region


def _region_site_id(region: dict[str, Any]) -> str | None:
    site_id = region.get("site_id")
    return site_id if isinstance(site_id, str) and site_id else None


def _safe_image_name(name: str) -> bool:
    return not any(character in name for character in ("/", "\\", ":")) and Path(name).suffix.lower() in IMAGE_SUFFIXES


def _region_assets(region: dict[str, Any]) -> dict[str, Path]:
    root = IMAGE_DIR.resolve()
    options = {"default": root / region["image_name"]} if region.get("image_name") else {}
    folder = root / region["id"]
    if folder.is_dir() and not folder.is_symlink():
        for path in sorted(folder.iterdir(), key=lambda child: child.name.casefold()):
            if _safe_image_name(path.name):
                asset_id = hashlib.sha256(path.name.encode()).hexdigest()[:24]
                options[asset_id] = path
    return {key: path for key, path in options.items() if path.is_file() and path.resolve().is_relative_to(root)}


def _region_image_path(region: dict[str, Any], asset_id: str = "default") -> Path:
    path = _region_assets(region).get(asset_id)
    if path is None:
        raise AppError(503, "REGION_IMAGE_UNAVAILABLE", "区域原始图片不可用")
    return path


def _media_type(path: Path) -> str:
    return {".png": "image/png", ".webp": "image/webp"}.get(path.suffix.lower(), "image/jpeg")


def _region_listing(region_id: str, region: dict[str, Any]) -> dict[str, Any]:
    base_url = f"/api/regions/{region_id}/image"
    images = [
        {"id": key, "name": f"默认图片 · {path.name}" if key == "default" else path.name,
         "image_url": base_url if key == "default" else f"{base_url}?asset={key}"}
        for key, path in _region_assets(region).items()
    ]
    video_kind, video = _region_video(region)
    return {"id": region_id, "name": region["name"], "site_id": _region_site_id(region), "map_point": region.get("map_point"),
            "images": images, "image_url": images[0]["image_url"] if images else None,
            "video_url": f"/api/regions/{region_id}/video" if video else None,
            "video_name": region.get("video_name"), "video_kind": video_kind,
            "upload_max_bytes": get_settings().upload_max_bytes}


def list_regions() -> dict[str, Any]:
    return {
        "items": [
            _region_listing(region_id, region)
            for region_id, region in _regions().items()
        ]
    }


def get_region_image(region_id: str, asset_id: str = "default") -> FileResponse:
    path = _region_image_path(_region(region_id), asset_id)
    return FileResponse(path, media_type=_media_type(path), headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"})


def _local_video(filename: str | None) -> Path | None:
    if filename is None or not VIDEO_NAME_PATTERN.fullmatch(filename):
        return None
    root = VIDEO_DIR.resolve()
    candidate = root / filename
    if candidate.is_symlink() or not candidate.is_file():
        return None
    path = candidate.resolve()
    return path if path.is_relative_to(root) and path.stat().st_size else None


def _region_video(region: dict[str, Any]) -> tuple[str, Path | None]:
    path = _local_video(region.get("video_name"))
    if path is not None:
        return "regional", path
    if region.get("map_point") or region["id"] == "region-life":
        for filename in SAMPLE_VIDEO_NAMES:
            if path := _local_video(filename):
                return "sample", path
    return "missing", None


def get_region_video(region_id: str) -> FileResponse:
    _, path = _region_video(_region(region_id))
    if path is None:
        raise AppError(404, "REGION_VIDEO_UNAVAILABLE", "该区域的录像尚未放入 video 目录")
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"})


def get_campus_map() -> FileResponse:
    path = MAP_DIR / "map.png"
    if not path.is_file():
        raise AppError(404, "CAMPUS_MAP_UNAVAILABLE", "map/map.png 不可用")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"})


def _discard_result(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _invalid_output(message: str) -> AppError:
    return AppError(502, "MODEL_OUTPUT_INVALID", message)


def _nonnegative_integer(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _invalid_output(f"区域识别结果缺少有效 {field_name}")
    return value


def _positive_integer(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _invalid_output(f"区域识别结果缺少有效 {field_name}")
    return value


def _validate_model_result(result: dict[str, Any], output_path: Path, result_dir: Path) -> None:
    count = _nonnegative_integer(result.get("count"), "检测数量")
    _nonnegative_integer(result.get("inference_ms"), "推理耗时")
    _nonnegative_integer(result.get("model_load_ms"), "模型加载耗时")
    _nonnegative_integer(result.get("annotation_ms"), "标注耗时")
    _nonnegative_integer(result.get("provider_elapsed_ms"), "模型服务耗时")
    image_width = _positive_integer(result.get("image_width"), "图片宽度")
    image_height = _positive_integer(result.get("image_height"), "图片高度")
    if not isinstance(result.get("model_version"), str) or not result["model_version"]:
        raise _invalid_output("区域识别结果缺少模型版本")
    if not isinstance(result.get("device"), str) or not result["device"]:
        raise _invalid_output("区域识别结果缺少推理设备")
    if isinstance(result.get("imgsz"), bool) or result.get("imgsz") != 640:
        raise _invalid_output("区域识别结果的 imgsz 必须为 640")
    detections = result.get("detections")
    if not isinstance(detections, list) or len(detections) != count:
        raise _invalid_output("区域识别数量与检测明细不一致")
    for detection in detections:
        if not isinstance(detection, dict):
            raise _invalid_output("区域识别检测明细必须是对象")
        confidence = detection.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise _invalid_output("区域识别检测置信度无效")
        bbox = detection.get("bbox_xyxy")
        if not isinstance(bbox, list) or len(bbox) != 4:
            raise _invalid_output("区域识别检测框必须包含四个坐标")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in bbox):
            raise _invalid_output("区域识别检测框坐标必须是有限数值")
        x1, y1, x2, y2 = bbox
        if not 0 <= x1 < x2 <= image_width or not 0 <= y1 < y2 <= image_height:
            raise _invalid_output("区域识别检测框坐标超出图片范围或顺序无效")
    if not RESULT_FILENAME_PATTERN.fullmatch(output_path.name) or output_path.resolve().parent != result_dir.resolve():
        raise _invalid_output("区域标注图路径不在授权范围内")
    try:
        annotation_valid = output_path.is_file() and output_path.stat().st_size > 0
    except OSError:
        annotation_valid = False
    if not annotation_valid:
        raise AppError(502, "MODEL_ANNOTATION_MISSING", "本地模型未生成有效标注图")


def _site_capacity(snapshot: dict[str, Any], site_id: str | None) -> int | None:
    if site_id is None:
        return None
    sites = snapshot.get("sites", [])
    if not isinstance(sites, list):
        return None
    for site in sites:
        if not isinstance(site, dict) or site.get("id") != site_id:
            continue
        capacity = site.get("capacity")
        if isinstance(capacity, int) and not isinstance(capacity, bool) and capacity > 0:
            return capacity
        return None
    return None


def _build_metrics(detections: list[dict[str, Any]], image_width: int, image_height: int, count: int, capacity: int | None) -> dict[str, Any]:
    confidences = [
        float(detection.get("confidence"))
        for detection in detections
        if isinstance(detection.get("confidence"), (int, float))
        and not isinstance(detection.get("confidence"), bool)
        and math.isfinite(float(detection.get("confidence")))
        and 0 <= float(detection.get("confidence")) <= 1
    ]
    low_confidence_count = sum(value < LOW_CONFIDENCE_THRESHOLD for value in confidences)
    coverage_area = sum(
        (detection["bbox_xyxy"][2] - detection["bbox_xyxy"][0]) * (detection["bbox_xyxy"][3] - detection["bbox_xyxy"][1])
        for detection in detections
    )
    return {
        "average_confidence": round(sum(confidences) / len(confidences), 6) if confidences else None,
        "min_confidence": round(min(confidences), 6) if confidences else None,
        "max_confidence": round(max(confidences), 6) if confidences else None,
        "low_confidence_count": low_confidence_count,
        "low_confidence_ratio": round(low_confidence_count / len(confidences), 6) if confidences else None,
        "coverage_ratio": round(coverage_area / (image_width * image_height), 6),
        "capacity": capacity,
        "usage_ratio": round(count / capacity, 6) if capacity is not None else None,
    }


def _build_alerts(count: int, metrics: dict[str, Any]) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []
    usage_ratio = metrics["usage_ratio"]
    if usage_ratio is not None and usage_ratio >= 0.85:
        alerts.append({"code": "REGION_BIKE_ACCUMULATION", "severity": "CRITICAL", "message": "区域单车堆积"})
    elif usage_ratio is not None and usage_ratio >= 0.7:
        alerts.append({"code": "REGION_BIKE_ACCUMULATION", "severity": "WARNING", "message": "区域单车堆积"})
    elif usage_ratio is not None and usage_ratio <= 0.1:
        alerts.append({"code": "REGION_BIKE_SHORTAGE", "severity": "WARNING", "message": "区域单车缺车"})
    if count == 0:
        alerts.append({"code": "NO_TARGET_DETECTED", "severity": "WARNING", "message": "未检测到目标，请复核画面"})
    low_confidence_ratio = metrics["low_confidence_ratio"]
    if low_confidence_ratio is not None and low_confidence_ratio > 0.35:
        alerts.append({"code": "LOW_CONFIDENCE_RATIO", "severity": "WARNING", "message": "低置信度目标比例过高，请复核识别结果"})
    if not alerts:
        alerts.append({"code": "NORMAL", "severity": "INFO", "message": "区域单车数量处于舒适区间"})
    return alerts


def _recommended_quantity(count: int, capacity: int) -> int:
    deviation = math.ceil(abs(count - capacity * COMFORT_USAGE_RATIO))
    return max(1, min(12, deviation))


def _build_suggestion(site_id: str | None, count: int, metrics: dict[str, Any]) -> dict[str, Any]:
    usage_ratio = metrics["usage_ratio"]
    capacity = metrics["capacity"]
    if usage_ratio is not None and capacity is not None and usage_ratio >= COMFORT_USAGE_RATIO:
        quantity = _recommended_quantity(count, capacity)
        severity = "CRITICAL" if usage_ratio >= 0.85 else "WARNING"
        return {
            "type": "BIKE_TRANSFER",
            "direction": "OUT",
            "site_id": site_id,
            "recommended_quantity": quantity,
            "reason": f"按70%舒适水位估算建议调出{quantity}辆，路线与库存由人工工单再次校验",
            "severity": severity,
        }
    if usage_ratio is not None and capacity is not None and usage_ratio <= 0.1:
        quantity = _recommended_quantity(count, capacity)
        return {
            "type": "BIKE_TRANSFER",
            "direction": "IN",
            "site_id": site_id,
            "recommended_quantity": quantity,
            "reason": f"按70%舒适水位估算建议调入{quantity}辆，路线与库存由人工工单再次校验",
            "severity": "WARNING",
        }
    reason = "区域单车数量处于70%舒适水位附近，无需调拨" if capacity is not None else "缺少有效站点容量，暂不生成调拨建议"
    return {"type": "NONE", "direction": "NONE", "site_id": site_id, "recommended_quantity": 0, "reason": reason, "severity": "INFO"}


def recognize_region(region_id: str, force: bool = False, asset_id: str = "default") -> dict[str, Any]:
    request_started = time.perf_counter()
    snapshot = get_snapshot()
    region = _regions_from_snapshot(snapshot).get(region_id)
    if region is None:
        raise AppError(404, "REGION_NOT_FOUND", "区域不存在")
    settings = get_settings()
    weights = require_model_weights(settings)
    image_path = _region_image_path(region, asset_id)
    cache_key = f"{region_id}:{asset_id}"
    site_id = _region_site_id(region)
    capacity = _site_capacity(snapshot, site_id)
    try:
        fingerprint = _recognition_fingerprint(image_path, weights, settings.model_confidence, site_id, capacity)
    except OSError as exc:
        raise AppError(503, "REGION_IMAGE_UNAVAILABLE", "区域原始图片或模型权重状态不可读取") from exc
    if fingerprint[2] > settings.upload_max_bytes:
        raise AppError(413, "REGION_IMAGE_TOO_LARGE", "区域原图超过模型输入大小限制")
    if not force:
        cached = _cached_recognition(cache_key, fingerprint)
        if cached is not None:
            remember_analysis(cached, "区域目录图片")
            return {**cached, "timings_ms": {"service_ms": round((time.perf_counter() - request_started) * 1000)}}
    if not _recognition_slots.acquire(blocking=False):
        raise AppError(503, "MODEL_QUEUE_FULL", "区域识别队列已满，请稍后再试")
    lock = _region_locks[hash(region_id) % len(_region_locks)]
    try:
        remaining = settings.model_timeout_seconds - (time.perf_counter() - request_started)
        if remaining <= 0 or not lock.acquire(timeout=remaining):
            raise AppError(504, "MODEL_INFERENCE_TIMEOUT", "等待同区域识别超时")
        try:
            if not force:
                cached = _cached_recognition(cache_key, fingerprint)
                if cached is not None:
                    remember_analysis(cached, "区域目录图片")
                    return {**cached, "timings_ms": {"service_ms": round((time.perf_counter() - request_started) * 1000)}}
            waited = time.perf_counter() - request_started
            payload = _recognize_uncached(region_id, image_path, weights, settings.model_confidence, site_id, capacity, settings.model_timeout_seconds - waited, request_started)
            remember_analysis(payload, "区域目录图片")
            _store_recognition(cache_key, fingerprint, payload)
            return payload
        finally:
            lock.release()
    finally:
        _recognition_slots.release()


def _recognize_uncached(region_id: str, image_path: Path, weights: Path, confidence: float, site_id: str | None, capacity: int | None, timeout: float, request_started: float, uploaded: bool = False) -> dict[str, Any]:
    if timeout <= 0:
        raise AppError(504, "MODEL_INFERENCE_TIMEOUT", "区域识别请求已超过时限")
    result_dir = image_path.parent if uploaded else _result_dir()
    try:
        result_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AppError(503, "REGION_RESULT_UNAVAILABLE", "区域标注结果目录不可用") from exc

    output_path = result_dir / f"{uuid.uuid4().hex}.jpg"

    provider_started = time.perf_counter()
    try:
        try:
            result = _model_worker.recognize(weights, image_path, confidence, output_path, timeout)
        except ModelWorkerTimeout as exc:
            raise AppError(504, "MODEL_INFERENCE_TIMEOUT", str(exc)) from exc
        except ModelWorkerProtocolError as exc:
            raise AppError(502, "MODEL_OUTPUT_INVALID", "模型 worker 返回了无效响应") from exc
        except ModelWorkerUnavailable as exc:
            raise AppError(503, "MODEL_PROVIDER_UNAVAILABLE", "区域识别模型 worker 无法启动") from exc
        except ModelWorkerCrashed as exc:
            details = {"return_code": exc.return_code} if exc.return_code is not None else None
            raise AppError(503, "MODEL_INFERENCE_FAILED", "区域识别模型 worker 异常退出，下次请求将重新启动", details) from exc
        except ModelWorkerInferenceError as exc:
            error_output = f"{exc.error_type} {exc}".lower()
            if "pil" in error_output and ("no module named" in error_output or "importerror" in error_output):
                raise AppError(503, "MODEL_DEPENDENCY_UNAVAILABLE", "区域识别所需的图像处理依赖不可用") from exc
            raise AppError(503, "MODEL_INFERENCE_FAILED", "区域图片模型推理失败") from exc
        except ModelWorkerError as exc:
            raise AppError(503, "MODEL_PROVIDER_UNAVAILABLE", "区域识别模型 worker 不可用") from exc
        _validate_model_result(result, output_path, result_dir)
        provider_elapsed_ms = max(0, round((time.perf_counter() - provider_started) * 1000))
        annotated_image_url = f"/api/regions/results/{output_path.name}"
        if uploaded:
            annotated_image_url = "data:image/jpeg;base64," + base64.b64encode(output_path.read_bytes()).decode("ascii")
    except Exception:
        _discard_result(output_path)
        raise
    finally:
        if uploaded:
            _discard_result(output_path)
    detections = result["detections"]
    metrics = _build_metrics(detections, result["image_width"], result["image_height"], result["count"], capacity)
    payload = {
        "region_id": region_id,
        "site_id": site_id,
        "count": result["count"],
        "annotated_image_url": annotated_image_url,
        "result_id": output_path.stem,
        "inference_ms": result["inference_ms"],
        "model_load_ms": result["model_load_ms"],
        "annotation_ms": result["annotation_ms"],
        "provider_elapsed_ms": provider_elapsed_ms,
        "image_width": result["image_width"],
        "image_height": result["image_height"],
        "device": result["device"],
        "imgsz": result["imgsz"],
        "model_version": result["model_version"],
        "detections": detections,
        "metrics": metrics,
        "alerts": _build_alerts(result["count"], metrics),
        "suggestion": _build_suggestion(site_id, result["count"], metrics),
        "rule_version": REGION_RULE_VERSION,
        "cache_hit": False,
        "timings_ms": {**result.get("timings_ms", {}), "request_before_worker_ms": round((provider_started - request_started) * 1000), "service_ms": round((time.perf_counter() - request_started) * 1000)},
    }
    return payload


def remember_analysis(payload: dict[str, Any], origin: str, owner: str | None = None) -> None:
    data = {key: payload[key] for key in ("region_id", "site_id", "count", "metrics", "alerts", "suggestion", "model_version")}
    data["image_origin"] = origin
    data["metric_capacity_basis"] = "区域配置参考容量，人工调拨使用当前运营站点容量"
    with _analysis_lock:
        _analysis_records.pop(payload["result_id"], None)
        _analysis_records[payload["result_id"]] = (time.monotonic() + 1800, owner, data)
        while len(_analysis_records) > 64:
            _analysis_records.pop(next(iter(_analysis_records)))


def recognition_context(result_id: str, actor_id: str) -> dict[str, Any]:
    with _analysis_lock:
        record = _analysis_records.get(result_id)
    if record is None or record[0] <= time.monotonic() or record[1] not in (None, actor_id):
        raise AppError(404, "REGION_ANALYSIS_UNAVAILABLE", "识别记录已失效，请重新识别后再生成 AI 建议")
    return record[2]


def recognize_upload(region_id: str, content: bytearray, media_type: str, actor_id: str, origin: RegionFrameOrigin = "upload") -> dict[str, Any]:
    started = time.perf_counter()
    snapshot = get_snapshot()
    region = _regions_from_snapshot(snapshot).get(region_id)
    if region is None:
        raise AppError(404, "REGION_NOT_FOUND", "区域不存在")
    settings = get_settings()
    weights = require_model_weights(settings)
    image_format, suffix = REGION_UPLOAD_TYPES[media_type]
    if not _recognition_slots.acquire(blocking=False):
        raise AppError(503, "MODEL_QUEUE_FULL", "区域识别队列已满，请稍后再试")
    try:
        try:
            with Image.open(BytesIO(content), formats=(image_format,)) as image:
                if image.width * image.height > 32_000_000 or getattr(image, "is_animated", False):
                    raise AppError(422, "REGION_UPLOAD_LIMIT", "请选择不超过 3200 万像素的静态图片")
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise AppError(422, "REGION_UPLOAD_INVALID", "图片内容不完整，或与声明的格式不一致") from None
        with TemporaryDirectory(prefix="campusflow-region-") as temp:
            path = Path(temp) / f"input{suffix}"
            path.write_bytes(content)
            is_sample = origin == "sample-video" or (origin == "video" and _region_video(region)[0] != "regional")
            site_id = None if is_sample else _region_site_id(region)
            capacity = _site_capacity(snapshot, site_id)
            remaining = settings.model_timeout_seconds - (time.perf_counter() - started)
            payload = _recognize_uncached(region_id, path, weights, settings.model_confidence, site_id, capacity, remaining, started, uploaded=True)
        origin_label = "共用示例录像截帧" if is_sample else "区域录像截帧" if origin == "video" else "现场临时上传，区域由操作者指定"
        remember_analysis(payload, origin_label, actor_id)
        return payload
    finally:
        _recognition_slots.release()


def get_region_result(filename: str) -> FileResponse:
    if not RESULT_FILENAME_PATTERN.fullmatch(filename):
        raise AppError(404, "REGION_RESULT_NOT_FOUND", "区域标注结果不存在")
    path = _result_dir() / filename
    if not path.is_file():
        raise AppError(404, "REGION_RESULT_NOT_FOUND", "区域标注结果不存在")
    return FileResponse(path, media_type=_media_type(path), headers={"Cache-Control": "no-store"})


def shutdown_model_worker() -> None:
    _model_worker.close()
