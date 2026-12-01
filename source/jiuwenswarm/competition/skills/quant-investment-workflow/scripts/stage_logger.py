"""Workflow and lightweight resource logging."""
from __future__ import annotations

import contextlib
import csv
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None


def _normalise_token_usage(payload):
    if not payload:
        return None
    usage = payload.get("usage", payload)
    aliases = {
        "input": ("input", "input_tokens", "prompt_tokens"),
        "output": ("output", "output_tokens", "completion_tokens"),
        "total": ("total", "total_tokens"),
    }
    result = {}
    for target, names in aliases.items():
        value = next((usage[name] for name in names if usage.get(name) is not None), None)
        if value is not None:
            result[target] = int(value)
    if "input" not in result or "output" not in result:
        raise ValueError("token usage must provide input and output token counts")
    result["total"] = result.get("total", result["input"] + result["output"])
    if min(result.values()) < 0 or result["total"] < result["input"] + result["output"]:
        raise ValueError("token usage contains invalid counts")
    result["source"] = payload.get("source", "jiuwenswarm_request_usage")
    result["request_id"] = payload.get("request_id")
    result["model"] = payload.get("model")
    result["status"] = "provided"
    return result


def load_request_token_usage(path: Path | None = None):
    payload = None
    if path is not None:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    elif os.environ.get("JIUWENSWARM_TOKEN_USAGE_JSON"):
        payload = json.loads(os.environ["JIUWENSWARM_TOKEN_USAGE_JSON"])
    elif os.environ.get("JIUWENSWARM_TOKEN_USAGE_FILE"):
        usage_path = Path(os.environ["JIUWENSWARM_TOKEN_USAGE_FILE"])
        payload = json.loads(usage_path.read_text(encoding="utf-8-sig"))
    return _normalise_token_usage(payload)


class StageLogger:
    def __init__(self, *, token_usage_path: Path | None = None, sample_interval=0.25):
        self.started = time.perf_counter()
        self.process = psutil.Process(os.getpid()) if psutil else None
        self.stages = []
        self._nvidia_smi = shutil.which("nvidia-smi")
        self.sample_interval = max(0.05, float(sample_interval))
        self.request_tokens = load_request_token_usage(token_usage_path)
        self._samples = []
        self._stop_event = threading.Event()
        if self.process:
            self.process.cpu_percent(None)
        self._sampler = threading.Thread(target=self._sample_loop, daemon=True)
        self._sampler.start()

    def _sample_loop(self):
        while not self._stop_event.is_set():
            self._samples.append({"elapsed_seconds": round(time.perf_counter() - self.started, 6), **self._snapshot()})
            self._stop_event.wait(self.sample_interval)

    def _finish_sampling(self):
        if not self._stop_event.is_set():
            self._stop_event.set()
            self._sampler.join(timeout=max(1.0, self.sample_interval * 4))
            self._samples.append({"elapsed_seconds": round(time.perf_counter() - self.started, 6), **self._snapshot()})

    def _snapshot(self):
        rss = None
        cpu = None
        if self.process:
            try:
                rss = self.process.memory_info().rss / 1024 / 1024
                cpu = self.process.cpu_percent(None)
            except psutil.Error:
                pass
        gpus = []
        if self._nvidia_smi:
            command = [
                self._nvidia_smi,
                "--query-gpu=index,name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ]
            try:
                result = subprocess.run(
                    command, capture_output=True, text=True, timeout=2, check=True
                )
                for row in csv.reader(result.stdout.splitlines()):
                    gpus.append(
                        {
                            "index": int(row[0].strip()),
                            "name": row[1].strip(),
                            "utilization_percent": float(row[2]),
                            "memory_used_mb": float(row[3]),
                            "memory_total_mb": float(row[4]),
                            "scope": "host_gpu",
                        }
                    )
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        return {
            "process_cpu_percent": cpu,
            "process_rss_mb": round(rss, 3) if rss is not None else None,
            "gpus": gpus,
        }

    @contextlib.contextmanager
    def stage(self, name):
        wall = time.perf_counter()
        cpu = time.process_time()
        before = self._snapshot()
        record = {"name": name, "status": "running"}
        try:
            yield record
            record["status"] = "completed"
        except Exception as exc:
            record["status"] = "failed"
            record["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            record["elapsed_seconds"] = round(time.perf_counter() - wall, 6)
            record["cpu_seconds"] = round(time.process_time() - cpu, 6)
            record["resources"] = {"before": before, "after": self._snapshot()}
            record["tokens"] = {
                "input": 0,
                "output": 0,
                "total": 0,
                "source": "deterministic_stage_no_model_call",
            }
            self.stages.append(record)

    def write(self, output: Path):
        self._finish_sampling()
        elapsed = round(time.perf_counter() - self.started, 6)
        workflow = {"status": "completed", "elapsed_seconds": elapsed, "stages": self.stages}
        (output / "workflow_log.json").write_text(
            json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        snapshots = self._samples or [
            snap
            for stage in self.stages
            for snap in (stage["resources"]["before"], stage["resources"]["after"])
        ]
        gpu_rows = [gpu for snap in snapshots for gpu in snap["gpus"]]
        rss_values = [snap["process_rss_mb"] for snap in snapshots if snap["process_rss_mb"] is not None]
        resource = {
            "schema_version": "2.0",
            "scope": "jiuwenswarm_request_and_deterministic_quant_pipeline",
            "end_to_end": {"elapsed_seconds": elapsed},
            "tokens": self.request_tokens or {
                "input": None,
                "output": None,
                "total": None,
                "source": "jiuwenswarm_request_usage_not_provided",
                "status": "not_provided",
            },
            "peaks": {
                "process_cpu_percent": max(
                    (snap["process_cpu_percent"] for snap in snapshots if snap["process_cpu_percent"] is not None),
                    default=None,
                ),
                "process_rss_mb": max(rss_values) if rss_values else None,
                "gpu_utilization_percent": max(
                    (gpu["utilization_percent"] for gpu in gpu_rows), default=None
                ),
                "gpu_memory_used_mb": max(
                    (gpu["memory_used_mb"] for gpu in gpu_rows), default=None
                ),
            },
            "sampling": {
                "interval_seconds": self.sample_interval,
                "sample_count": len(snapshots),
                "cpu_scope": "current_process; may exceed 100% on multi-core systems",
                "gpu_scope": "host GPU as reported by nvidia-smi",
                "gpu_available": bool(gpu_rows),
                "gpu_unavailable_reason": None if gpu_rows else "nvidia-smi unavailable or no NVIDIA GPU detected",
            },
            "samples": snapshots,
            "stages": self.stages,
        }
        (output / "resource_log.json").write_text(
            json.dumps(resource, ensure_ascii=False, indent=2), encoding="utf-8"
        )
