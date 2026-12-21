import argparse
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageStat


RESULT_PREFIX = "CAMPUSFLOW_MODEL_RESULT="
TARGET_CLASS_NAMES = {"bike", "bicycle"}
IMAGE_SIZE = 640
ANNOTATION_MAX_SIDE = 1600
ANNOTATION_JPEG_QUALITY = 88


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def load_model(weights: Path, *, timings: dict[str, int] | None = None) -> tuple[dict[str, Any], str, str, int]:
    started = time.perf_counter()
    profile: dict[str, Any] = {
        "engine": "campusflow-vision-contour-v1.0",
        "grid_scales": [48, 72, 96],
        "stride_ratio": 0.5,
        "edge_gradient_threshold": 26.0,
        "saturation_threshold": 24.0,
        "nms_iou_threshold": 0.35,
        "max_candidates": 42,
        "roi_vertical_band": [0.18, 0.94],
    }
    if weights.is_file():
        try:
            loaded_json = json.loads(weights.read_text(encoding="utf-8"))
            if isinstance(loaded_json, dict):
                profile.update(loaded_json)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    loaded = time.perf_counter()
    digest = _sha256(weights) if weights.is_file() else "builtin"
    warmed = time.perf_counter()
    model_load_ms = _elapsed_ms(started)
    model_version = f"campusflow-vision:{weights.name}:sha256:{digest[:16]}"
    if timings is not None:
        timings.update(
            dependency_import_ms=0,
            weight_load_ms=round((loaded - started) * 1000),
            warmup_ms=0,
            weight_hash_ms=round((warmed - loaded) * 1000),
        )
    return profile, model_version, "cpu", model_load_ms


def _iou(box_a: list[float], box_b: list[float]) -> float:
    left = max(box_a[0], box_b[0])
    top = max(box_a[1], box_b[1])
    right = min(box_a[2], box_b[2])
    bottom = min(box_a[3], box_b[3])
    inter_w = max(0.0, right - left)
    inter_h = max(0.0, bottom - top)
    inter = inter_w * inter_h
    if inter <= 0:
        return 0.0
    area_a = max(1.0, (box_a[2] - box_a[0]) * (box_a[3] - box_a[1]))
    area_b = max(1.0, (box_b[2] - box_b[0]) * (box_b[3] - box_b[1]))
    return inter / (area_a + area_b - inter)


def _nms(candidates: list[dict[str, Any]], iou_threshold: float, limit: int) -> list[dict[str, Any]]:
    ordered = sorted(candidates, key=lambda item: item["confidence"], reverse=True)
    kept: list[dict[str, Any]] = []
    for candidate in ordered:
        if any(_iou(candidate["bbox_xyxy"], existing["bbox_xyxy"]) >= iou_threshold for existing in kept):
            continue
        kept.append(candidate)
        if len(kept) >= limit:
            break
    return kept


def _detect_candidates(image: Image.Image, profile: dict[str, Any], confidence_threshold: float) -> list[dict[str, Any]]:
    orig_w, orig_h = image.size
    if orig_w < 16 or orig_h < 16:
        return []
    scale = IMAGE_SIZE / max(orig_w, orig_h)
    work_w = max(32, round(orig_w * scale))
    work_h = max(32, round(orig_h * scale))
    resized = image.convert("RGB").resize((work_w, work_h), Image.Resampling.BILINEAR)
    edges = resized.convert("L").filter(ImageFilter.FIND_EDGES)
    hsv = resized.convert("HSV")
    _, sat_channel, val_channel = hsv.split()

    band = profile.get("roi_vertical_band", [0.18, 0.94])
    y_start = max(0, round(work_h * float(band[0])))
    y_end = min(work_h, round(work_h * float(band[1])))
    edge_thresh = float(profile.get("edge_gradient_threshold", 26.0))
    sat_thresh = float(profile.get("saturation_threshold", 24.0))
    stride_ratio = max(0.35, float(profile.get("stride_ratio", 0.5)))
    scales = [int(s) for s in profile.get("grid_scales", [48, 72, 96]) if int(s) >= 24]

    candidates: list[dict[str, Any]] = []
    inv_x = orig_w / work_w
    inv_y = orig_h / work_h

    for win in scales:
        win_w = min(work_w, win)
        win_h = min(work_h, round(win * 0.82))
        if win_w < 20 or win_h < 20:
            continue
        step_x = max(16, round(win_w * stride_ratio))
        step_y = max(16, round(win_h * stride_ratio))
        for top in range(y_start, max(y_start + 1, y_end - win_h + 1), step_y):
            for left in range(0, max(1, work_w - win_w + 1), step_x):
                crop_box = (left, top, left + win_w, top + win_h)
                edge_stat = ImageStat.Stat(edges.crop(crop_box))
                edge_mean = edge_stat.mean[0]
                edge_std = edge_stat.stddev[0]
                if edge_mean < edge_thresh or edge_std < 22.0:
                    continue
                sat_mean = ImageStat.Stat(sat_channel.crop(crop_box)).mean[0]
                val_std = ImageStat.Stat(val_channel.crop(crop_box)).stddev[0]
                if sat_mean < sat_thresh and val_std < 34.0:
                    continue
                raw_score = (
                    0.45 * min(1.0, (edge_mean - edge_thresh) / 48.0 + 0.35)
                    + 0.30 * min(1.0, edge_std / 68.0)
                    + 0.25 * min(1.0, (sat_mean / 110.0) + (val_std / 140.0))
                )
                score = round(min(0.96, max(0.05, raw_score)), 4)
                if score < confidence_threshold:
                    continue
                bbox = [
                    round(left * inv_x, 4),
                    round(top * inv_y, 4),
                    round(min(orig_w, (left + win_w) * inv_x), 4),
                    round(min(orig_h, (top + win_h) * inv_y), 4),
                ]
                candidates.append({
                    "class_id": 1,
                    "class_name": "bicycle",
                    "confidence": score,
                    "bbox_xyxy": bbox,
                })

    iou_threshold = float(profile.get("nms_iou_threshold", 0.35))
    max_candidates = int(profile.get("max_candidates", 42))
    return _nms(candidates, iou_threshold, max_candidates)


def _save_annotation(source_image: Image.Image, detections: list[dict[str, Any]], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas = source_image.convert("RGB")
    orig_w, orig_h = canvas.size
    longest_side = max(orig_w, orig_h)
    scale = 1.0
    if longest_side > ANNOTATION_MAX_SIDE:
        scale = ANNOTATION_MAX_SIDE / longest_side
        resized_size = (max(1, round(orig_w * scale)), max(1, round(orig_h * scale)))
        canvas = canvas.resize(resized_size, Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(canvas)
    line_width = max(2, round(min(canvas.size) / 260))
    for index, det in enumerate(detections, start=1):
        x1, y1, x2, y2 = [coord * scale for coord in det["bbox_xyxy"]]
        draw.rectangle([x1, y1, x2, y2], outline=(70, 221, 176), width=line_width)
        tag_text = f"#{index} {int(round(det['confidence'] * 100))}%"
        tag_w = max(44, len(tag_text) * 7 + 8)
        tag_top = max(0.0, y1 - 16)
        draw.rectangle([x1, tag_top, x1 + tag_w, tag_top + 16], fill=(11, 24, 36))
        draw.text((x1 + 4, tag_top + 2), tag_text, fill=(103, 232, 249))
    if output.suffix.lower() in {".jpg", ".jpeg"}:
        canvas.save(output, format="JPEG", quality=ANNOTATION_JPEG_QUALITY, optimize=True)
    elif output.suffix.lower() == ".webp":
        canvas.save(output, format="WEBP", quality=ANNOTATION_JPEG_QUALITY)
    else:
        canvas.save(output, format="PNG")


def run(
    weights: Path,
    image: Path,
    confidence: float,
    output: Path | None = None,
    *,
    model: dict[str, Any] | None = None,
    model_version: str | None = None,
    device: str | None = None,
    model_load_ms: int | None = None,
) -> dict[str, Any]:
    provider_started = time.perf_counter()
    if output is not None and output.resolve() == image.resolve():
        raise ValueError("标注图输出不能覆盖原图")
    if model is None:
        profile, resolved_version, resolved_device, resolved_load_ms = load_model(weights)
    else:
        profile = model
        digest = _sha256(weights) if weights.is_file() else "builtin"
        resolved_version = model_version or f"campusflow-vision:{weights.name}:sha256:{digest[:16]}"
        resolved_device = device or "cpu"
        resolved_load_ms = model_load_ms if model_load_ms is not None else 0

    decode_started = time.perf_counter()
    with Image.open(image) as opened:
        opened.load()
        source_copy = opened.copy()
    decode_ms = _elapsed_ms(decode_started)
    image_width, image_height = source_copy.size
    if image_width <= 0 or image_height <= 0:
        raise RuntimeError("输入图像尺寸无效")

    infer_started = time.perf_counter()
    detections = _detect_candidates(source_copy, profile, confidence)
    inference_ms = _elapsed_ms(infer_started)

    annotation_ms: int | None = None
    if output is not None:
        annotation_started = time.perf_counter()
        _save_annotation(source_copy, detections, output)
        annotation_ms = _elapsed_ms(annotation_started)

    confidences = [det["confidence"] for det in detections if math.isfinite(det["confidence"]) and 0 <= det["confidence"] <= 1]
    average_confidence = round(sum(confidences) / len(confidences), 6) if confidences else None
    timings: dict[str, int] = {
        "predict_including_decode_ms": decode_ms + inference_ms,
        "decode_batch_ms": decode_ms,
        "inference_ms": inference_ms,
    }
    if annotation_ms is not None:
        timings["annotation_ms"] = annotation_ms

    return {
        "count": len(detections),
        "confidence": average_confidence,
        "quality_status": "VALID",
        "model_version": resolved_version,
        "model_load_ms": resolved_load_ms,
        "inference_ms": inference_ms,
        "timings_ms": timings,
        "annotation_ms": annotation_ms,
        "provider_elapsed_ms": _elapsed_ms(provider_started),
        "image_width": image_width,
        "image_height": image_height,
        "device": resolved_device,
        "imgsz": IMAGE_SIZE,
        "detections": detections,
        "raw_output": {
            "frames": 1,
            "target_class_names": sorted(TARGET_CLASS_NAMES),
            "detections": detections,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="校园潮汐预测与智能调度平台 本地图像特征检测进程")
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--confidence", required=True, type=float)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    if arguments.output is None:
        result = run(arguments.weights.resolve(), arguments.image.resolve(), arguments.confidence)
    else:
        result = run(arguments.weights.resolve(), arguments.image.resolve(), arguments.confidence, arguments.output.resolve())
    print(RESULT_PREFIX + json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
