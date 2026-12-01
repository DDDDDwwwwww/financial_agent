"""End-to-end resource telemetry for one Agent request."""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import psutil
except ImportError:  # Minimal/package-build environments may omit optional runtime deps.
    psutil = None


def _fallback_rss_mb() -> float | None:
    if os.name == "nt":
        import ctypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        try:
            reader = ctypes.windll.psapi.GetProcessMemoryInfo
            ok = reader(
                ctypes.windll.kernel32.GetCurrentProcess(),
                ctypes.byref(counters),
                counters.cb,
            )
            return counters.WorkingSetSize / 1024 / 1024 if ok else None
        except (AttributeError, OSError):
            return None
    try:
        import resource

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return rss / 1024 / 1024 if sys.platform == "darwin" else rss / 1024
    except (ImportError, OSError):
        return None


def _safe_name(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in value)
    return cleaned[:120] or "unknown"


def _number(mapping: dict[str, Any], *keys: str) -> int:
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                pass
    return 0


class AgentResourceTracker:
    """Sample local resources and aggregate model usage for one request."""

    def __init__(
        self,
        *,
        request_id: str,
        session_id: str,
        output_root: Path,
        model: str = "",
        sample_interval: float = 0.5,
    ) -> None:
        self.request_id = request_id
        self.session_id = session_id
        self.model = model
        self.output_root = Path(output_root)
        self.sample_interval = max(0.1, float(sample_interval))
        self.started_at = datetime.now(timezone.utc)
        self.started_perf = time.perf_counter()
        self._process = psutil.Process(os.getpid()) if psutil is not None else None
        self._previous_cpu_time = time.process_time()
        self._previous_cpu_wall = self.started_perf
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._active_stage = "agent_execution"
        self._stage_started = self.started_perf
        self._stage_intervals: list[dict[str, Any]] = []
        self._samples: list[dict[str, Any]] = []
        self._usage_records: list[dict[str, Any]] = []
        self._finished: tuple[dict[str, Any], Path] | None = None

    def start(self) -> None:
        self._prime_cpu_counters()
        self._sample()
        self._thread = threading.Thread(
            target=self._sample_loop,
            name=f"resource-telemetry-{_safe_name(self.request_id)}",
            daemon=True,
        )
        self._thread.start()

    def _prime_cpu_counters(self) -> None:
        if psutil is None or self._process is None:
            return
        try:
            self._process.cpu_percent(None)
            for child in self._process.children(recursive=True):
                child.cpu_percent(None)
        except (psutil.Error, OSError):
            pass
        psutil.cpu_percent(None)

    def _sample_loop(self) -> None:
        while not self._stop.wait(self.sample_interval):
            self._sample()

    def _process_tree(self) -> list[Any]:
        if psutil is None or self._process is None:
            return []
        try:
            return [self._process, *self._process.children(recursive=True)]
        except (psutil.Error, OSError):
            return [self._process]

    def _gpu_snapshot(self) -> list[dict[str, Any]]:
        if not self._nvidia_smi:
            return []
        command = [
            self._nvidia_smi,
            "--query-gpu=index,name,utilization.gpu,memory.used,memory.total",
            "--format=csv,noheader,nounits",
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=2,
                check=True,
            )
            rows = csv.reader(result.stdout.splitlines())
            return [
                {
                    "index": int(row[0].strip()),
                    "name": row[1].strip(),
                    "utilization_percent": float(row[2]),
                    "memory_used_mb": float(row[3]),
                    "memory_total_mb": float(row[4]),
                    "scope": "host_gpu",
                }
                for row in rows
                if len(row) >= 5
            ]
        except (OSError, ValueError, subprocess.SubprocessError):
            return []

    def _sample(self) -> None:
        if psutil is None:
            now = time.perf_counter()
            cpu_now = time.process_time()
            wall_delta = max(now - self._previous_cpu_wall, 1e-9)
            cpu = 100 * (cpu_now - self._previous_cpu_time) / wall_delta
            rss_mb = _fallback_rss_mb()
            system_cpu = None
            self._previous_cpu_time = cpu_now
            self._previous_cpu_wall = now
        else:
            cpu = 0.0
            rss = 0
            for process in self._process_tree():
                try:
                    cpu += process.cpu_percent(None)
                    rss += process.memory_info().rss
                except (psutil.Error, OSError):
                    continue
            rss_mb = rss / 1024 / 1024
            system_cpu = psutil.cpu_percent(None)
        sample = {
            "offset_seconds": round(time.perf_counter() - self.started_perf, 4),
            "stage": self._active_stage,
            "process_tree_cpu_percent": round(cpu, 3),
            "system_cpu_percent": (
                round(system_cpu, 3) if system_cpu is not None else None
            ),
            "process_tree_rss_mb": round(rss_mb, 3) if rss_mb is not None else None,
            "gpus": self._gpu_snapshot(),
        }
        with self._lock:
            self._samples.append(sample)

    def set_stage(self, stage: str) -> None:
        stage = str(stage or "agent_execution").strip() or "agent_execution"
        now = time.perf_counter()
        with self._lock:
            if stage == self._active_stage:
                return
            self._stage_intervals.append(
                {
                    "name": self._active_stage,
                    "start_offset_seconds": round(self._stage_started - self.started_perf, 6),
                    "end_offset_seconds": round(now - self.started_perf, 6),
                    "elapsed_seconds": round(now - self._stage_started, 6),
                }
            )
            self._active_stage = stage
            self._stage_started = now
        self._sample()

    @staticmethod
    def _tool_name(payload: Any) -> str:
        if not isinstance(payload, dict):
            return "unknown"
        tool = payload.get("tool_call", payload)
        if not isinstance(tool, dict):
            return "unknown"
        function = tool.get("function")
        if isinstance(function, dict) and function.get("name"):
            return str(function["name"])
        return str(tool.get("name") or tool.get("tool_name") or "unknown")

    def record_chunk(self, chunk_type: str, payload: Any) -> None:
        if chunk_type == "tool_call":
            self.set_stage(f"tool:{self._tool_name(payload)}")
            return
        if chunk_type == "tool_result":
            self.set_stage("agent_reasoning")
            return
        if chunk_type != "llm_usage":
            return
        data = payload if isinstance(payload, dict) else {}
        usage = data.get("usage_metadata", data)
        if not isinstance(usage, dict):
            return
        stage = str(
            data.get("stage")
            or data.get("agent_name")
            or data.get("member_name")
            or self._active_stage
        )
        record = {
            "offset_seconds": round(time.perf_counter() - self.started_perf, 6),
            "stage": stage,
            "input_tokens": _number(usage, "input_tokens", "prompt_tokens"),
            "output_tokens": _number(usage, "output_tokens", "completion_tokens"),
            "total_tokens": _number(usage, "total_tokens"),
            "input_cost": usage.get("input_cost"),
            "output_cost": usage.get("output_cost"),
            "total_cost": usage.get("total_cost"),
        }
        if record["total_tokens"] == 0:
            record["total_tokens"] = record["input_tokens"] + record["output_tokens"]
        with self._lock:
            self._usage_records.append(record)
        self.set_stage("agent_reasoning")

    @staticmethod
    def _peak(values: list[Any]) -> float | None:
        usable = [float(value) for value in values if value is not None]
        return max(usable) if usable else None

    def _stage_summaries(self) -> list[dict[str, Any]]:
        usage_stages = {record["stage"] for record in self._usage_records}
        interval_stages = {item["name"] for item in self._stage_intervals}
        sample_stages = {sample["stage"] for sample in self._samples}
        summaries = []
        for stage in sorted(usage_stages | interval_stages | sample_stages):
            samples = [sample for sample in self._samples if sample["stage"] == stage]
            usage = [record for record in self._usage_records if record["stage"] == stage]
            gpus = [gpu for sample in samples for gpu in sample["gpus"]]
            summaries.append(
                {
                    "name": stage,
                    "elapsed_seconds": round(
                        sum(
                            item["elapsed_seconds"]
                            for item in self._stage_intervals
                            if item["name"] == stage
                        ),
                        6,
                    ),
                    "tokens": {
                        "input": sum(item["input_tokens"] for item in usage),
                        "output": sum(item["output_tokens"] for item in usage),
                        "total": sum(item["total_tokens"] for item in usage),
                    },
                    "peaks": {
                        "process_tree_cpu_percent": self._peak(
                            [item["process_tree_cpu_percent"] for item in samples]
                        ),
                        "system_cpu_percent": self._peak(
                            [item["system_cpu_percent"] for item in samples]
                        ),
                        "process_tree_rss_mb": self._peak(
                            [item["process_tree_rss_mb"] for item in samples]
                        ),
                        "gpu_utilization_percent": self._peak(
                            [item["utilization_percent"] for item in gpus]
                        ),
                        "gpu_memory_used_mb": self._peak(
                            [item["memory_used_mb"] for item in gpus]
                        ),
                    },
                    "sample_count": len(samples),
                }
            )
        return summaries

    def finish(self, *, status: str = "completed") -> tuple[dict[str, Any], Path]:
        with self._lock:
            if self._finished is not None:
                return self._finished
        now = time.perf_counter()
        with self._lock:
            self._stage_intervals.append(
                {
                    "name": self._active_stage,
                    "start_offset_seconds": round(self._stage_started - self.started_perf, 6),
                    "end_offset_seconds": round(now - self.started_perf, 6),
                    "elapsed_seconds": round(now - self._stage_started, 6),
                }
            )
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(3.0, self.sample_interval * 3))
        self._sample()
        ended_at = datetime.now(timezone.utc)
        gpu_rows = [gpu for sample in self._samples for gpu in sample["gpus"]]
        summary = {
            "schema_version": "1.0",
            "scope": "agent_request_end_to_end",
            "request_id": self.request_id,
            "session_id": self.session_id,
            "status": status,
            "model": self.model,
            "started_at": self.started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
            "end_to_end": {
                "elapsed_seconds": round(time.perf_counter() - self.started_perf, 6)
            },
            "tokens": {
                "input": sum(item["input_tokens"] for item in self._usage_records),
                "output": sum(item["output_tokens"] for item in self._usage_records),
                "total": sum(item["total_tokens"] for item in self._usage_records),
                "provider_records": len(self._usage_records),
            },
            "peaks": {
                "process_tree_cpu_percent": self._peak(
                    [item["process_tree_cpu_percent"] for item in self._samples]
                ),
                "system_cpu_percent": self._peak(
                    [item["system_cpu_percent"] for item in self._samples]
                ),
                "process_tree_rss_mb": self._peak(
                    [item["process_tree_rss_mb"] for item in self._samples]
                ),
                "gpu_utilization_percent": self._peak(
                    [item["utilization_percent"] for item in gpu_rows]
                ),
                "gpu_memory_used_mb": self._peak(
                    [item["memory_used_mb"] for item in gpu_rows]
                ),
            },
            "measurement_notes": {
                "cpu_memory_scope": "AgentServer process tree on the evaluation host",
                "gpu_scope": "host-wide nvidia-smi snapshot; provider-managed remote GPU is not observable",
                "token_scope": "all llm_usage events emitted during this Agent request",
            },
            "stages": self._stage_summaries(),
            "usage_records": self._usage_records,
            "stage_intervals": self._stage_intervals,
            "samples": self._samples,
        }
        day_dir = self.output_root / self.started_at.strftime("%Y%m%d")
        day_dir.mkdir(parents=True, exist_ok=True)
        output_path = day_dir / f"{_safe_name(self.request_id)}.json"
        output_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with self._lock:
            self._finished = (summary, output_path)
        return self._finished


def telemetry_enabled() -> bool:
    return os.getenv("JIUWENSWARM_RESOURCE_TELEMETRY", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def telemetry_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    configured = (config or {}).get("resource_telemetry", {})
    enabled = configured.get("enabled", True)
    env_enabled = os.getenv("JIUWENSWARM_RESOURCE_TELEMETRY")
    if env_enabled is not None:
        enabled = env_enabled.strip().lower() not in {"0", "false", "no", "off"}
    interval = os.getenv("JIUWENSWARM_RESOURCE_SAMPLE_INTERVAL", configured.get("sample_interval", 0.5))
    return {
        "enabled": bool(enabled),
        "sample_interval": max(0.1, float(interval)),
        "output_dir": str(configured.get("output_dir", "resource_logs")),
        "artifact_finalizer_enabled": bool(configured.get("artifact_finalizer_enabled", True)),
    }
