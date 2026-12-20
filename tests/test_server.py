"""MCP server import and tool registration."""

from __future__ import annotations

import asyncio
import json

from claude_delegate_openweight.server import mcp, registered_tool_names


def test_server_imports_and_registers_tools() -> None:
    names = registered_tool_names()
    assert "delegate_health" in names
    assert "delegate_implement" in names
    tools = asyncio.run(mcp.list_tools())
    by_name = {tool.name: tool for tool in tools}
    implement = by_name["delegate_implement"]
    schema = implement.input_schema
    assert "task" in schema["properties"]
    assert "target_files" in schema["properties"]
    assert "working_dir" in schema["properties"]
    assert "max_turns" in schema["properties"]
    assert "resume_session_id" in schema["properties"]
    assert schema["required"] == ["task"]
    health = by_name["delegate_health"]
    assert "quick" in health.input_schema["properties"]


def test_delegate_implement_tool_returns_json(monkeypatch, tmp_path) -> None:
    from claude_delegate_openweight.config import DelegateConfig
    from claude_delegate_openweight import server

    config = DelegateConfig(
        base_url="http://127.0.0.1:8000",
        model="qwen4",
        auth_token="dummy",
        allowed_tools="Read,Edit,Write,Glob,Grep,Bash",
        timeout_seconds=5,
        max_turns=None,
        claude_bin="claude",
        permission_prompts="off",
    )
    monkeypatch.setattr(server, "load_config", lambda: config)
    monkeypatch.setattr(
        server,
        "run_delegate_implement",
        lambda *args, **kwargs: {
            "ok": True,
            "fallback": False,
            "exit_code": 0,
            "stdout": "done",
            "session_id": "sess-1",
        },
    )
    payload = json.loads(server.delegate_implement("Do a thing", working_dir=str(tmp_path)))
    assert payload["ok"] is True
    assert payload["fallback"] is False
    assert payload["session_id"] == "sess-1"
