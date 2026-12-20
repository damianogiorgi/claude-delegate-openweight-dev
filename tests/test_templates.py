"""Drop-in Claude Code templates stay complete and free of private hosts."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"


def test_mcp_template_uses_uv_and_local_defaults() -> None:
    payload = json.loads((TEMPLATES / ".mcp.json").read_text(encoding="utf-8"))
    server = payload["mcpServers"]["claude-delegate-openweight"]
    assert server["command"] == "uv"
    assert "run" in server["args"]
    assert server["env"]["DELEGATE_BASE_URL"] == "http://127.0.0.1:8000"
    assert server["env"]["DELEGATE_MODEL"] == "qwen4"
    text = (TEMPLATES / ".mcp.json").read_text(encoding="utf-8")
    assert "amazonaws.com" not in text
    assert "AKIA" not in text


def test_settings_deny_direct_edits() -> None:
    payload = json.loads(
        (TEMPLATES / ".claude" / "settings.local.json").read_text(encoding="utf-8")
    )
    assert payload["permissions"]["deny"] == ["Edit", "Write"]


def test_claude_md_forbids_silent_fallback() -> None:
    text = (TEMPLATES / "CLAUDE.md").read_text(encoding="utf-8")
    assert "delegate_implement" in text
    assert "delegate_health" in text
    assert "git diff" in text
    assert "Never silently fall back" in text
