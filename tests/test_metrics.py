"""JSONL metrics writing and worker output parsing."""

from __future__ import annotations

import json
from pathlib import Path

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.metrics import (
    append_metrics_record,
    build_metrics_record,
    resolve_metrics_path,
)
from claude_delegate_openweight.worker_output import parse_worker_output


def test_parse_json_and_stream_json_session_fields() -> None:
    payload = {
        "type": "result",
        "session_id": "sess-1",
        "is_error": False,
        "num_turns": 3,
        "result": "done",
        "usage": {
            "input_tokens": 4,
            "output_tokens": 5,
            "cache_read_input_tokens": 6,
            "cache_creation_input_tokens": 7,
        },
    }
    parsed = parse_worker_output(json.dumps(payload))
    assert parsed["parsed"] is True
    assert parsed["session_id"] == "sess-1"
    assert parsed["num_turns"] == 3
    assert parsed["usage"]["output_tokens"] == 5

    stream = "\n".join(
        [
            json.dumps({"type": "system", "session_id": "sess-2"}),
            json.dumps(
                {
                    "type": "result",
                    "session_id": "sess-2",
                    "is_error": False,
                    "num_turns": 1,
                    "result": "ok",
                    "usage": {"input_tokens": 1, "output_tokens": 2},
                }
            ),
        ]
    )
    streamed = parse_worker_output(stream)
    assert streamed["session_id"] == "sess-2"
    assert streamed["result"] == "ok"


def test_metrics_record_omits_secrets(config: DelegateConfig, tmp_path: Path) -> None:
    path = resolve_metrics_path(config, tmp_path)
    assert path == (tmp_path / ".delegate" / "runs.jsonl").resolve()
    record = build_metrics_record(
        config=config,
        session_id="sess-9",
        resumed=True,
        duration_sec=1.25,
        exit_code=0,
        is_error=False,
        num_turns=2,
        usage={"input_tokens": 8, "output_tokens": 3},
        git_diff_shortstat=" 1 file changed, 1 insertion(+)",
    )
    assert "auth_token" not in record
    assert "prompt" not in record
    append_metrics_record(path, record)
    loaded = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert loaded["session_id"] == "sess-9"
    assert loaded["resumed"] is True
    assert loaded["model"] == "qwen4"
    assert loaded["timestamp"].endswith("Z")
