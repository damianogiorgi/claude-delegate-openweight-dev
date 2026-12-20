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
    assert server["env"]["DELEGATE_PERMISSION_MODE"] == "acceptEdits"
    text = (TEMPLATES / ".mcp.json").read_text(encoding="utf-8")
    assert "amazonaws.com" not in text
    assert "AKIA" not in text


def test_settings_deny_direct_edits_and_agent() -> None:
    payload = json.loads(
        (TEMPLATES / ".claude" / "settings.local.json").read_text(encoding="utf-8")
    )
    assert payload["permissions"]["deny"] == ["Edit", "Write", "Agent"]


def test_worker_settings_deny_dangerous_actions() -> None:
    payload = json.loads((TEMPLATES / "worker-settings.json").read_text(encoding="utf-8"))
    deny = payload["permissions"]["deny"]
    for rule in (
        "Bash(git commit*)",
        "Bash(git push*)",
        "Bash(git reset*)",
        "Bash(git checkout*)",
        "Bash(git switch*)",
        "Bash(git rebase*)",
        "Bash(git stash*)",
        "WebFetch",
        "WebSearch",
    ):
        assert rule in deny
    packaged = json.loads(
        (ROOT / "src" / "claude_delegate_openweight" / "worker_settings.json").read_text(
            encoding="utf-8"
        )
    )
    assert packaged["permissions"]["deny"] == deny


def test_claude_md_forbids_silent_fallback_and_documents_resume() -> None:
    text = (TEMPLATES / "CLAUDE.md").read_text(encoding="utf-8")
    assert "delegate_implement" in text
    assert "delegate_health" in text
    assert "git diff" in text
    assert "Never silently fall back" in text
    assert "resume_session_id" in text
    assert "session_id" in text


def test_template_gitignore_covers_delegate_runtime() -> None:
    text = (TEMPLATES / ".gitignore").read_text(encoding="utf-8")
    assert ".delegate/" in text
