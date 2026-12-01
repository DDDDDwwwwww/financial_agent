import json
import time

from jiuwenswarm.server.runtime.resource_telemetry import AgentResourceTracker


def test_tracker_aggregates_usage_and_writes_log(tmp_path):
    tracker = AgentResourceTracker(
        request_id="request/1",
        session_id="session-1",
        output_root=tmp_path,
        model="test-model",
        sample_interval=0.1,
    )
    tracker.start()
    tracker.record_chunk(
        "llm_usage",
        {
            "stage": "planning",
            "usage_metadata": {
                "input_tokens": 100,
                "output_tokens": 25,
                "total_tokens": 125,
            },
        },
    )
    tracker.record_chunk("tool_call", {"tool_call": {"name": "quant_data"}})
    time.sleep(0.12)
    tracker.record_chunk("tool_result", {})
    summary, path = tracker.finish()

    assert path.exists()
    assert summary["scope"] == "agent_request_end_to_end"
    assert summary["tokens"] == {
        "input": 100,
        "output": 25,
        "total": 125,
        "provider_records": 1,
    }
    assert any(stage["name"] == "planning" for stage in summary["stages"])
    assert any(stage["name"] == "tool:quant_data" for stage in summary["stages"])
    assert json.loads(path.read_text(encoding="utf-8"))["request_id"] == "request/1"


def test_tracker_aggregates_aliases_and_finish_is_idempotent(tmp_path):
    tracker = AgentResourceTracker(
        request_id="request-2", session_id="session-2", output_root=tmp_path,
        sample_interval=0.1,
    )
    tracker.start()
    tracker.record_chunk("llm_usage", {"usage_metadata": {"prompt_tokens": 7, "completion_tokens": 3}})
    tracker.record_chunk("llm_usage", {"usage_metadata": {"input_tokens": 11, "output_tokens": 5, "total_tokens": 16}})
    first = tracker.finish(status="failed")
    second = tracker.finish(status="completed")
    assert first == second
    assert first[0]["status"] == "failed"
    assert first[0]["tokens"]["input"] == 18
    assert first[0]["tokens"]["output"] == 8
    assert first[0]["tokens"]["total"] == 26


def test_tracker_writes_zero_usage_request(tmp_path):
    tracker = AgentResourceTracker(request_id="zero", session_id="s", output_root=tmp_path)
    tracker.start()
    summary, _ = tracker.finish()
    assert summary["tokens"]["total"] == 0
    assert summary["tokens"]["provider_records"] == 0
