"""Project setup helper merges files without clobbering existing config."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPLY = ROOT / "skills" / "setup-openweight-delegate" / "apply_setup.py"


def _apply(target: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(APPLY),
            "--target",
            str(target),
            "--repo",
            str(ROOT),
            *extra,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def test_fresh_project_gets_templates_and_restart_notice(tmp_path: Path) -> None:
    result = _apply(tmp_path)
    mcp = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    settings = json.loads(
        (tmp_path / ".claude" / "settings.local.json").read_text(encoding="utf-8")
    )
    claude_md = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    server = mcp["mcpServers"]["claude-delegate-openweight"]

    assert str(ROOT) in server["args"]
    assert "/absolute/path/to/claude-delegate-openweight-dev" not in server["args"]
    assert server["env"]["DELEGATE_BASE_URL"] == "http://127.0.0.1:8000"
    assert server["env"]["DELEGATE_MODEL"] == "qwen4"
    assert settings["permissions"]["deny"] == ["Edit", "Write", "Agent"]
    assert "<!-- openweight-delegate:start -->" in claude_md
    assert "delegate_implement" in claude_md
    assert "session startup" in result.stdout
    assert "restart `claude`" in result.stdout
    assert "delegate_health" in result.stdout


def test_merge_preserves_existing_mcp_servers_and_settings(tmp_path: Path) -> None:
    (tmp_path / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "other-server": {"command": "other", "args": []},
                    "claude-delegate-openweight": {
                        "command": "uv",
                        "args": ["run"],
                        "env": {"CUSTOM_KEEP": "yes", "DELEGATE_MODEL": "old"},
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.local.json").write_text(
        json.dumps(
            {
                "permissions": {"allow": ["Read"], "deny": ["WebFetch"]},
                "env": {"FOO": "bar"},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "CLAUDE.md").write_text("# Existing project notes\n", encoding="utf-8")

    _apply(tmp_path, "--base-url", "http://127.0.0.1:9000", "--model", "custom-model")

    mcp = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    settings = json.loads(
        (tmp_path / ".claude" / "settings.local.json").read_text(encoding="utf-8")
    )
    claude_md = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")

    assert "other-server" in mcp["mcpServers"]
    server = mcp["mcpServers"]["claude-delegate-openweight"]
    assert server["env"]["CUSTOM_KEEP"] == "yes"
    assert server["env"]["DELEGATE_BASE_URL"] == "http://127.0.0.1:9000"
    assert server["env"]["DELEGATE_MODEL"] == "custom-model"
    assert settings["env"]["FOO"] == "bar"
    assert settings["permissions"]["allow"] == ["Read"]
    assert settings["permissions"]["deny"] == ["WebFetch", "Edit", "Write", "Agent"]
    assert claude_md.startswith("# Existing project notes\n")
    assert "<!-- openweight-delegate:start -->" in claude_md


def test_claude_md_section_is_idempotent(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("# Keep me\n", encoding="utf-8")
    _apply(tmp_path)
    first = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    _apply(tmp_path)
    second = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert first == second
    assert first.count("<!-- openweight-delegate:start -->") == 1
    assert first.startswith("# Keep me\n")


def test_git_exclude_is_idempotent_and_respects_tracked_claude_md(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "CLAUDE.md").write_text("# Tracked instructions\n", encoding="utf-8")
    subprocess.run(["git", "add", "CLAUDE.md"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=dev@example.com", "-c", "user.name=Dev", "commit", "-m", "init"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    first = _apply(tmp_path)
    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    _apply(tmp_path)
    exclude_again = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")

    assert ".delegate/" in exclude
    assert ".mcp.json" in exclude
    assert ".claude/settings.local.json" in exclude
    assert exclude.splitlines().count(".mcp.json") == 1
    assert exclude_again.splitlines().count(".delegate/") == 1
    assert "CLAUDE.md" not in [
        line.strip() for line in exclude.splitlines() if line.strip() == "CLAUDE.md"
    ]
    assert "already tracked" in first.stdout


def test_newly_created_claude_md_is_excluded_in_git_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    result = _apply(tmp_path)
    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert "CLAUDE.md" in exclude.splitlines()
    assert "newly created" in result.stdout
