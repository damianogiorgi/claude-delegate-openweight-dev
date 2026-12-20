"""Parse Claude Code ``--output-format json`` / ``stream-json`` worker output."""

from __future__ import annotations

import json
from typing import Any


def _as_dict(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _extract_usage(payload: dict[str, Any]) -> dict[str, Any]:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return {}
    extracted: dict[str, Any] = {}
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        if key in usage:
            extracted[key] = usage[key]
    return extracted


def parse_worker_output(stdout: str) -> dict[str, Any]:
    """Extract session metadata from Claude Code JSON or stream-json stdout.

    Returns a dict with ``parsed`` (bool) plus any of: ``session_id``,
    ``is_error``, ``num_turns``, ``result``, ``usage``. Unparseable text
    yields ``parsed: False``.
    """

    text = (stdout or "").strip()
    empty = {
        "parsed": False,
        "session_id": None,
        "is_error": None,
        "num_turns": None,
        "result": None,
        "usage": {},
    }
    if not text:
        return empty

    payload = _load_json_object(text)
    if payload is None:
        payload = _load_stream_json_result(text)
    if payload is None:
        return empty

    session_id = payload.get("session_id")
    if session_id is not None:
        session_id = str(session_id)
    is_error = payload.get("is_error")
    if is_error is not None:
        is_error = bool(is_error)
    num_turns = payload.get("num_turns")
    if isinstance(num_turns, bool) or not isinstance(num_turns, int):
        num_turns = None
    result = payload.get("result")
    if result is not None and not isinstance(result, str):
        result = json.dumps(result, ensure_ascii=True)
    return {
        "parsed": True,
        "session_id": session_id,
        "is_error": is_error,
        "num_turns": num_turns,
        "result": result,
        "usage": _extract_usage(payload),
        "subtype": payload.get("subtype"),
    }


def _load_json_object(text: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return _as_dict(payload)


def _load_stream_json_result(text: str) -> dict[str, Any] | None:
    last_result: dict[str, Any] | None = None
    last_session: str | None = None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = _as_dict(item)
        if payload is None:
            continue
        if payload.get("session_id"):
            last_session = str(payload["session_id"])
        if payload.get("type") == "result" or "session_id" in payload:
            last_result = payload
    if last_result is None:
        return None
    if last_session and not last_result.get("session_id"):
        last_result = dict(last_result)
        last_result["session_id"] = last_session
    return last_result
