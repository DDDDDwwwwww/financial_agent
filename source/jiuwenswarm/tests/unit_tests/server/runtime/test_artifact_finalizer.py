import json

from jiuwenswarm.server.runtime.artifact_finalizer import (
    RESOURCE_END,
    RESOURCE_START,
    finalize_declared_artifacts,
)


def _summary():
    return {
        "request_id": "r1",
        "tokens": {"input": 100, "output": 20, "total": 120},
        "end_to_end": {"elapsed_seconds": 3.5},
        "peaks": {"system_cpu_percent": 50.0, "process_tree_rss_mb": 123.0},
    }


def test_finalizer_merges_business_log_and_updates_report_idempotently(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    resource = run / "resource_log.json"
    resource.write_text(json.dumps({"stages": [{"name": "factor"}], "business": True}), encoding="utf-8")
    report = run / "report.md"
    report.write_text("# Report\n", encoding="utf-8")
    (tmp_path / ".jiuwenswarm-artifacts.json").write_text(
        json.dumps({"schema_version": "1.0", "resource_log": "run/resource_log.json", "workflow_log": "run/workflow_log.json", "reports": ["run/report.md"]}),
        encoding="utf-8",
    )
    assert finalize_declared_artifacts(_summary(), trusted_roots=[tmp_path])[0]["status"] == "completed"
    finalize_declared_artifacts(_summary(), trusted_roots=[tmp_path])
    merged = json.loads(resource.read_text(encoding="utf-8"))
    assert merged["business"] is True
    assert merged["stages"] == [{"name": "factor"}]
    assert merged["tokens"]["total"] == 120
    text = report.read_text(encoding="utf-8")
    assert text.count(RESOURCE_START) == 1
    assert text.count(RESOURCE_END) == 1


def test_finalizer_rejects_path_outside_trusted_root(tmp_path):
    (tmp_path / ".jiuwenswarm-artifacts.json").write_text(
        json.dumps({"schema_version": "1.0", "resource_log": "../escape.json", "reports": []}),
        encoding="utf-8",
    )
    result = finalize_declared_artifacts(_summary(), trusted_roots=[tmp_path])[0]
    assert result["status"] == "failed"
    assert "outside trusted roots" in result["error"]
