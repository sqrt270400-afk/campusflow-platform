import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from .config import BACKEND_DIR
from .model_runner import load_model, run


WORKER_RESULT_PREFIX = "CAMPUSFLOW_MODEL_WORKER_RESULT="


class ModelWorkerError(RuntimeError):
    pass


class ModelWorkerTimeout(ModelWorkerError):
    pass


class ModelWorkerUnavailable(ModelWorkerError):
    pass


class ModelWorkerProtocolError(ModelWorkerError):
    pass


class ModelWorkerCrashed(ModelWorkerError):
    def __init__(self, message: str, return_code: int | None = None) -> None:
        super().__init__(message)
        self.return_code = return_code


class ModelWorkerInferenceError(ModelWorkerError):
    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(message)
        self.error_type = error_type


class ModelWorker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._stdout_queue: queue.Queue[str | None] | None = None
        self._stderr_output: deque[str] = deque(maxlen=80)
        self._python: str | None = None

    def _resolve_worker_python(self) -> str:
        if self._python is not None:
            return self._python
        candidates: list[str] = []
        configured = os.getenv("CF_MODEL_PYTHON", "").strip()
        if configured:
            candidates.append(configured)
        candidates.append(sys.executable)
        system_python = shutil.which("python")
        if system_python:
            candidates.append(system_python)
        seen: set[str] = set()
        for candidate in candidates:
            normalized = os.path.normcase(os.path.abspath(candidate))
            if normalized in seen:
                continue
            seen.add(normalized)
            try:
                probe = subprocess.run(
                    [candidate, "-c", "import PIL"],
                    capture_output=True,
                    timeout=90,
                )
            except (OSError, subprocess.TimeoutExpired):
                continue
            if probe.returncode == 0:
                self._python = candidate
                return candidate
        self._python = sys.executable
        return sys.executable

    def _read_stdout(self, stream: Any, output_queue: queue.Queue[str | None]) -> None:
        try:
            for line in stream:
                output_queue.put(line)
        finally:
            output_queue.put(None)

    def _read_stderr(self, stream: Any) -> None:
        for line in stream:
            self._stderr_output.append(line.rstrip())

    def _stop_process(self) -> None:
        process = self._process
        self._process = None
        self._stdout_queue = None
        if process is None:
            return
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=2)
        except (subprocess.TimeoutExpired, OSError):
            pass
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    def _ensure_process(self) -> subprocess.Popen[str]:
        if self._process is not None:
            if self._process.poll() is None:
                return self._process
            self._stop_process()
        environment = os.environ.copy()
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        try:
            process = subprocess.Popen(
                [self._resolve_worker_python(), "-m", "app.model_worker"],
                cwd=BACKEND_DIR,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                shell=False,
                env=environment,
            )
        except OSError as exc:
            raise ModelWorkerUnavailable("模型 worker 进程无法启动") from exc
        if process.stdin is None or process.stdout is None or process.stderr is None:
            self._process = process
            self._stop_process()
            raise ModelWorkerUnavailable("模型 worker 进程管道不可用")
        output_queue: queue.Queue[str | None] = queue.Queue()
        self._process = process
        self._stdout_queue = output_queue
        self._stderr_output.clear()
        threading.Thread(target=self._read_stdout, args=(process.stdout, output_queue), daemon=True).start()
        threading.Thread(target=self._read_stderr, args=(process.stderr,), daemon=True).start()
        return process

    def _read_response(self, process: subprocess.Popen[str], request_id: str, deadline: float) -> dict[str, Any]:
        output_queue = self._stdout_queue
        if output_queue is None:
            raise ModelWorkerProtocolError("模型 worker 输出通道不可用")
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ModelWorkerTimeout("模型 worker 识别超时")
            try:
                line = output_queue.get(timeout=remaining)
            except queue.Empty as exc:
                raise ModelWorkerTimeout("模型 worker 识别超时") from exc
            if line is None:
                raise ModelWorkerCrashed("模型 worker 进程已退出", process.poll())
            if not line.startswith(WORKER_RESULT_PREFIX):
                continue
            try:
                response = json.loads(line[len(WORKER_RESULT_PREFIX):])
            except json.JSONDecodeError as exc:
                raise ModelWorkerProtocolError("模型 worker 响应不是有效 JSON") from exc
            if not isinstance(response, dict) or response.get("request_id") != request_id:
                raise ModelWorkerProtocolError("模型 worker 响应请求 ID 不匹配")
            if response.get("ok") is False:
                error = response.get("error")
                if not isinstance(error, dict):
                    raise ModelWorkerProtocolError("模型 worker 错误响应无效")
                error_type = error.get("type")
                message = error.get("message")
                if not isinstance(error_type, str) or not isinstance(message, str):
                    raise ModelWorkerProtocolError("模型 worker 错误明细无效")
                raise ModelWorkerInferenceError(error_type, message)
            if response.get("ok") is not True or not isinstance(response.get("result"), dict):
                raise ModelWorkerProtocolError("模型 worker 成功响应无效")
            return response["result"]

    def recognize(self, weights: Path, image: Path, confidence: float, output: Path, timeout_seconds: float) -> dict[str, Any]:
        started = time.monotonic()
        deadline = started + timeout_seconds
        if not self._lock.acquire(timeout=timeout_seconds):
            raise ModelWorkerTimeout("区域识别排队超时，未启动本次推理")
        try:
            worker_started = time.monotonic()
            if worker_started >= deadline:
                raise ModelWorkerTimeout("区域识别排队超时，未启动本次推理")
            try:
                cold_worker = self._process is None or self._process.poll() is not None
                process = self._ensure_process()
                worker_start_ms = round((time.monotonic() - worker_started) * 1000) if cold_worker else 0
                request_id = uuid.uuid4().hex
                request = {
                    "request_id": request_id,
                    "operation": "recognize",
                    "weights": str(weights),
                    "image": str(image),
                    "confidence": confidence,
                    "output": str(output),
                }
                if process.stdin is None:
                    raise ModelWorkerProtocolError("模型 worker 输入通道不可用")
                process.stdin.write(json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n")
                process.stdin.flush()
                result = self._read_response(process, request_id, deadline)
                result["timings_ms"] = {**result.get("timings_ms", {}), "queue_ms": round((worker_started - started) * 1000), "worker_start_ms": worker_start_ms}
                return result
            except ModelWorkerInferenceError:
                raise
            except ModelWorkerUnavailable:
                raise
            except (ModelWorkerTimeout, ModelWorkerProtocolError, ModelWorkerCrashed):
                self._stop_process()
                raise
            except (BrokenPipeError, OSError) as exc:
                return_code = self._process.poll() if self._process is not None else None
                self._stop_process()
                raise ModelWorkerCrashed("模型 worker 通信失败", return_code) from exc
        finally:
            self._lock.release()

    def close(self) -> None:
        with self._lock:
            self._stop_process()


def _emit(request_id: Any, payload: dict[str, Any]) -> None:
    response = {"request_id": request_id, **payload}
    sys.stdout.write(WORKER_RESULT_PREFIX + json.dumps(response, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    sys.stdout.flush()


def serve() -> None:
    model: Any = None
    loaded_weights: tuple[Path, int, int] | None = None
    model_version: str | None = None
    device: str | None = None
    for line in sys.stdin:
        request_id: Any = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("请求必须是 JSON 对象")
            request_id = request.get("request_id")
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("请求 ID 无效")
            if request.get("operation") != "recognize":
                raise ValueError("不支持的 worker 操作")
            weights = Path(request["weights"]).resolve()
            image = Path(request["image"]).resolve()
            output_value = request.get("output")
            if not isinstance(output_value, str) or not output_value:
                raise ValueError("标注图输出路径无效")
            output = Path(output_value).resolve()
            confidence = float(request["confidence"])
            current_load_ms = 0
            timings: dict[str, int] = {}
            stat = weights.stat()
            version = (weights, stat.st_mtime_ns, stat.st_size)
            if model is None or loaded_weights != version:
                model, model_version, device, current_load_ms = load_model(weights, timings=timings)
                loaded_weights = version
            result = run(
                weights,
                image,
                confidence,
                output,
                model=model,
                model_version=model_version,
                device=device,
                model_load_ms=current_load_ms,
            )
            result["timings_ms"] = {**result.get("timings_ms", {}), **timings}
            _emit(request_id, {"ok": True, "result": result})
        except Exception as exc:
            _emit(request_id, {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}})


if __name__ == "__main__":
    serve()
