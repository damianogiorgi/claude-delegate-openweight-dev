"""Append-only JSONL metrics for delegate_implement runs.

Each line is a single run summary. Secrets, auth tokens, and implementation
prompts are never written.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from claude_delegate_openweight.config import DelegateConfig

METRIC_FIELDS = (
    "timestamp",
    "model",
    "session_id",
    "resumed",
    "duration_sec",
    "exit_code",
    "is_error",
    "num_turns",
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "git_diff_shortstat",
)


def resolve_metrics_path(config: DelegateConfig, working_dir: Path) -> Path | None:
    if not config.metrics_file:
        return None
    path = Path(config.metrics_file).expanduser()
    if not path.is_absolute():
        path = working_dir / path
    return path.resolve()


def build_metrics_record(
    *,
    config: DelegateConfig,
    session_id: str | None,
    resumed: bool,
    duration_sec: float,
    exit_code: int | None,
    is_error: bool,
    num_turns: int | None,
    usage: Mapping[str, Any] | None,
    git_diff_shortstat: str | None,
    timestamp: datetime | None = None,
) -> dict[str, Any]:
    usage = usage or {}
    stamp = timestamp or datetime.now(timezone.utc)
    record: dict[str, Any] = {
        "timestamp": stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": config.model,
        "session_id": session_id,
        "resumed": resumed,
        "duration_sec": duration_sec,
        "exit_code": exit_code,
        "is_error": is_error,
        "num_turns": num_turns,
        "git_diff_shortstat": git_diff_shortstat,
    }
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        if key in usage and usage[key] is not None:
            record[key] = usage[key]
    return record


def append_metrics_record(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(record), ensure_ascii=True, sort_keys=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
