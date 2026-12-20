"""Validate the /setup-openweight-delegate skill frontmatter and required steps."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "setup-openweight-delegate" / "SKILL.md"
APPLY = ROOT / "skills" / "setup-openweight-delegate" / "apply_setup.py"


def _frontmatter_and_body(text: str) -> tuple[dict[str, str], str]:
    assert text.startswith("---\n"), "SKILL.md must start with YAML frontmatter"
    end = text.find("\n---\n", 4)
    assert end != -1, "SKILL.md frontmatter must be closed with ---"
    raw = text[4:end]
    body = text[end + 5 :]
    fields: dict[str, str] = {}
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        assert ":" in line, f"invalid frontmatter line: {line}"
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()
    return fields, body


def test_skill_frontmatter_matches_claude_code_conventions() -> None:
    fields, body = _frontmatter_and_body(SKILL.read_text(encoding="utf-8"))
    assert fields["name"] == "setup-openweight-delegate"
    assert "description" in fields and fields["description"]
    assert "open-weight" in fields["description"].lower() or "delegate" in fields["description"].lower()
    assert fields.get("user-invocable", "true") in {"true", "yes", "on", "1"}
    assert "argument-hint" in fields
    assert body.strip()


def test_skill_documents_required_setup_steps() -> None:
    text = SKILL.read_text(encoding="utf-8")
    required = [
        "/setup-openweight-delegate",
        "CLAUDE_DELEGATE_OPENWEIGHT_ROOT",
        ".setup-openweight-delegate-root",
        "repo-root",
        "http://127.0.0.1:8000",
        "qwen4",
        ".mcp.json",
        "mcpServers",
        "claude-delegate-openweight",
        ".claude/settings.local.json",
        "permissions.deny",
        '"Edit"',
        '"Write"',
        '"Agent"',
        "<!-- openweight-delegate:start -->",
        "<!-- openweight-delegate:end -->",
        "templates/CLAUDE.md",
        ".git/info/exclude",
        ".delegate/",
        "already-tracked",
        "apply_setup.py",
        "session startup",
        "restart `claude`",
        "delegate_health",
    ]
    for needle in required:
        assert needle in text, f"SKILL.md is missing required text: {needle}"


def test_skill_requires_restart_notice_and_health_check() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert "Claude Code only reads `.mcp.json` and `.claude/settings.local.json`" in text
    assert "session startup" in text
    assert "must exit and restart `claude`" in text
    assert "delegate_health" in text
    assert "Do not skip this notice" in text


def test_apply_helper_is_present() -> None:
    assert APPLY.is_file()
    source = APPLY.read_text(encoding="utf-8")
    assert "def merge_mcp_json" in source
    assert "def merge_settings_local" in source
    assert "def merge_claude_md" in source
    assert "def update_git_exclude" in source
