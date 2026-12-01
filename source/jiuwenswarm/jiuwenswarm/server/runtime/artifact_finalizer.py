"""Finalize declared Agent artifacts with end-to-end request telemetry."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

MANIFEST_NAME = ".jiuwenswarm-artifacts.json"
RESOURCE_START = "<!-- JIUWENSWARM_RESOURCE_SUMMARY_START -->"
RESOURCE_END = "<!-- JIUWENSWARM_RESOURCE_SUMMARY_END -->"


def _inside(path: Path, roots: Iterable[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _resolve(base: Path, value: str, roots: list[Path]) -> Path:
    path = (base / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
    if not _inside(path, roots):
        raise ValueError(f"artifact path is outside trusted roots: {value}")
    return path


def _resource_markdown(summary: dict[str, Any]) -> str:
    tokens, peaks = summary.get("tokens", {}), summary.get("peaks", {})
    e2e = summary.get("end_to_end", {}).get("elapsed_seconds")
    def value(item: Any, suffix: str = "") -> str:
        return "N/A" if item is None else f"{item}{suffix}"
    return "\n".join([
        RESOURCE_START,
        "## Agent 端到端资源消耗",
        "",
        "| 指标 | 数值 |",
        "|---|---:|",
        f"| 输入 Token | {value(tokens.get('input'))} |",
        f"| 输出 Token | {value(tokens.get('output'))} |",
        f"| Token 总量 | {value(tokens.get('total'))} |",
        f"| 端到端耗时 | {value(e2e, ' 秒')} |",
        f"| 进程树 CPU 峰值 | {value(peaks.get('process_tree_cpu_percent'), '%')} |",
        f"| 系统 CPU 峰值 | {value(peaks.get('system_cpu_percent'), '%')} |",
        f"| 内存峰值 | {value(peaks.get('process_tree_rss_mb'), ' MB')} |",
        f"| GPU 峰值 | {value(peaks.get('gpu_utilization_percent'), '%')} |",
        f"| 显存峰值 | {value(peaks.get('gpu_memory_used_mb'), ' MB')} |",
        RESOURCE_END,
    ])


def _update_markdown(path: Path, summary: dict[str, Any]) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    block = _resource_markdown(summary)
    if RESOURCE_START in text and RESOURCE_END in text:
        before, tail = text.split(RESOURCE_START, 1)
        _, after = tail.split(RESOURCE_END, 1)
        text = before.rstrip() + "\n\n" + block + after
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def finalize_declared_artifacts(
    summary: dict[str, Any], *, trusted_roots: Iterable[str | Path]
) -> list[dict[str, Any]]:
    roots = [Path(root).expanduser().resolve() for root in trusted_roots if root]
    results: list[dict[str, Any]] = []
    if not roots:
        return results
    candidates = []
    for root in roots:
        candidates.append(root / MANIFEST_NAME)
        if root.is_dir():
            candidates.extend(root.glob(f"*/{MANIFEST_NAME}"))
    manifests = list(dict.fromkeys(path.resolve() for path in candidates if path.is_file()))
    for manifest in manifests:
        result: dict[str, Any] = {"manifest": str(manifest), "status": "completed"}
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8-sig"))
            if payload.get("schema_version") != "1.0":
                raise ValueError("unsupported artifact manifest schema_version")
            base = manifest.parent.resolve()
            resource_path = _resolve(base, payload["resource_log"], roots)
            existing = json.loads(resource_path.read_text(encoding="utf-8-sig")) if resource_path.exists() else {}
            merged = dict(existing)
            merged["agent_request"] = summary
            merged["tokens"] = summary.get("tokens", {})
            merged["end_to_end"] = summary.get("end_to_end", {})
            merged["agent_peaks"] = summary.get("peaks", {})
            merged["scope"] = "agent_request_and_business_pipeline"
            resource_path.parent.mkdir(parents=True, exist_ok=True)
            resource_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
            reports = payload.get("reports", [])
            for report in reports:
                _update_markdown(_resolve(base, report, roots), summary)
            result.update({"resource_log": str(resource_path), "reports": len(reports)})
        except Exception as exc:
            result.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
        results.append(result)
    return results
