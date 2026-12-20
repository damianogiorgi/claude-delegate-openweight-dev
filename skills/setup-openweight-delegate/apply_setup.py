#!/usr/bin/env python3
"""Safely install open-weight delegation files into a target project."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

MCP_SERVER_NAME = "claude-delegate-openweight"
REQUIRED_DENY = ("Edit", "Write", "Agent")
CLAUDE_MD_START = "<!-- openweight-delegate:start -->"
CLAUDE_MD_END = "<!-- openweight-delegate:end -->"
EXCLUDE_PATHS = (".delegate/", ".mcp.json", ".claude/settings.local.json")
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_MODEL = "qwen4"
PLACEHOLDER_REPO = "/absolute/path/to/claude-delegate-openweight-dev"


class SetupError(Exception):
    """Raised when the target project cannot be configured safely."""


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SetupError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SetupError(f"{path} must contain a JSON object")
    return payload


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _load_mcp_template(repo: Path) -> dict[str, Any]:
    template_path = repo / "templates" / ".mcp.json"
    if not template_path.is_file():
        raise SetupError(f"MCP template not found: {template_path}")
    payload = _read_json_object(template_path)
    servers = payload.get("mcpServers")
    if not isinstance(servers, dict) or MCP_SERVER_NAME not in servers:
        raise SetupError(f"{template_path} is missing mcpServers.{MCP_SERVER_NAME}")
    return payload


def _mcp_server_entry(
    repo: Path, base_url: str, model: str, existing: dict[str, Any] | None
) -> dict[str, Any]:
    template = _load_mcp_template(repo)["mcpServers"][MCP_SERVER_NAME]
    if not isinstance(template, dict):
        raise SetupError("MCP template server entry must be a JSON object")

    entry = json.loads(json.dumps(template))
    args = list(entry.get("args") or [])
    replaced = False
    for index, value in enumerate(args):
        if value == PLACEHOLDER_REPO:
            args[index] = str(repo)
            replaced = True
    if not replaced:
        # Keep the template shape: uv run --directory <repo> claude-delegate-openweight
        if "--directory" in args:
            dir_index = args.index("--directory") + 1
            if dir_index < len(args):
                args[dir_index] = str(repo)
            else:
                args.append(str(repo))
        else:
            args = ["run", "--directory", str(repo), "claude-delegate-openweight"]
    entry["args"] = args
    entry["command"] = entry.get("command") or "uv"
    entry["type"] = entry.get("type") or "stdio"

    env = {}
    if existing and isinstance(existing.get("env"), dict):
        env.update({str(key): str(value) for key, value in existing["env"].items()})
    template_env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
    for key, value in template_env.items():
        env.setdefault(str(key), str(value))
    env["DELEGATE_BASE_URL"] = base_url
    env["DELEGATE_MODEL"] = model
    entry["env"] = env
    return entry


def merge_mcp_json(target: Path, repo: Path, base_url: str, model: str) -> str:
    path = target / ".mcp.json"
    created = not path.exists()
    if created:
        payload: dict[str, Any] = {"mcpServers": {}}
        existing_entry = None
    else:
        payload = _read_json_object(path)
        servers = payload.get("mcpServers")
        if servers is None:
            payload["mcpServers"] = {}
            servers = payload["mcpServers"]
        if not isinstance(servers, dict):
            raise SetupError(f"{path} mcpServers must be a JSON object")
        existing_entry = servers.get(MCP_SERVER_NAME)
        if existing_entry is not None and not isinstance(existing_entry, dict):
            raise SetupError(f"{path} mcpServers.{MCP_SERVER_NAME} must be a JSON object")

    payload["mcpServers"][MCP_SERVER_NAME] = _mcp_server_entry(
        repo, base_url, model, existing_entry if isinstance(existing_entry, dict) else None
    )
    _write_json(path, payload)
    return "created" if created else "merged"


def merge_settings_local(target: Path, repo: Path) -> str:
    template_path = repo / "templates" / ".claude" / "settings.local.json"
    if not template_path.is_file():
        raise SetupError(f"settings template not found: {template_path}")
    template = _read_json_object(template_path)

    path = target / ".claude" / "settings.local.json"
    created = not path.exists()
    payload = template if created else _read_json_object(path)

    permissions = payload.get("permissions")
    if permissions is None:
        permissions = {}
        payload["permissions"] = permissions
    if not isinstance(permissions, dict):
        raise SetupError(f"{path} permissions must be a JSON object")

    deny = permissions.get("deny")
    if deny is None:
        deny = []
        permissions["deny"] = deny
    if not isinstance(deny, list):
        raise SetupError(f"{path} permissions.deny must be a JSON array")

    for rule in REQUIRED_DENY:
        if rule not in deny:
            deny.append(rule)

    _write_json(path, payload)
    return "created" if created else "merged"


def _delegation_section(repo: Path) -> str:
    template_path = repo / "templates" / "CLAUDE.md"
    if not template_path.is_file():
        raise SetupError(f"CLAUDE.md template not found: {template_path}")
    body = template_path.read_text(encoding="utf-8").strip() + "\n"
    return f"{CLAUDE_MD_START}\n{body}{CLAUDE_MD_END}\n"


def merge_claude_md(target: Path, repo: Path) -> str:
    path = target / "CLAUDE.md"
    section = _delegation_section(repo)
    if not path.exists():
        path.write_text(section, encoding="utf-8")
        return "created"

    existing = path.read_text(encoding="utf-8")
    start = existing.find(CLAUDE_MD_START)
    end = existing.find(CLAUDE_MD_END)
    if start != -1 and end != -1 and end > start:
        end += len(CLAUDE_MD_END)
        updated = existing[:start] + section.rstrip("\n") + existing[end:]
        if not updated.endswith("\n"):
            updated += "\n"
        path.write_text(updated, encoding="utf-8")
        return "updated"
    if start != -1 or end != -1:
        raise SetupError(
            f"{path} has incomplete open-weight delegation markers; "
            "fix or remove them before re-running setup"
        )

    separator = "" if existing.endswith("\n") or existing == "" else "\n"
    appended = existing + separator + ("\n" if existing else "") + section
    path.write_text(appended, encoding="utf-8")
    return "appended"


def _git_output(target: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(target), *args],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _is_git_repo(target: Path) -> bool:
    value = _git_output(target, "rev-parse", "--is-inside-work-tree")
    return value == "true"


def _is_tracked(target: Path, relative_path: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(target), "ls-files", "--error-unmatch", relative_path],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _exclude_file(target: Path) -> Path:
    git_path = _git_output(target, "rev-parse", "--git-path", "info/exclude")
    if not git_path:
        raise SetupError(f"could not resolve git exclude file for {target}")
    path = Path(git_path)
    if not path.is_absolute():
        path = (target / path).resolve()
    return path


def _append_exclude_lines(exclude_path: Path, lines: list[str]) -> list[str]:
    exclude_path.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude_path.read_text(encoding="utf-8") if exclude_path.exists() else ""
    present = {line.strip() for line in existing.splitlines()}
    added: list[str] = []
    missing = [line for line in lines if line not in present]
    if not missing:
        return added
    prefix = "" if existing == "" or existing.endswith("\n") else "\n"
    block = prefix + "\n".join(missing) + "\n"
    exclude_path.write_text(existing + block, encoding="utf-8")
    added.extend(missing)
    return added


def update_git_exclude(target: Path, claude_md_status: str) -> dict[str, Any]:
    report: dict[str, Any] = {
        "git_repo": False,
        "exclude_added": [],
        "claude_md_tracked": False,
        "claude_md_excluded": False,
        "claude_md_note": "",
    }
    if not _is_git_repo(target):
        report["claude_md_note"] = (
            "Target directory is not a git repository; skipped .git/info/exclude."
        )
        return report

    report["git_repo"] = True
    exclude_path = _exclude_file(target)
    lines = list(EXCLUDE_PATHS)
    tracked = _is_tracked(target, "CLAUDE.md")
    report["claude_md_tracked"] = tracked

    if tracked:
        report["claude_md_note"] = (
            "CLAUDE.md is already tracked by git, so it was left visible to git status."
        )
    elif claude_md_status == "created":
        lines.append("CLAUDE.md")
        report["claude_md_excluded"] = True
        report["claude_md_note"] = (
            "CLAUDE.md was newly created by this setup and added to .git/info/exclude "
            "so git status stays clean. Remove that exclude line if you want to commit it."
        )
    else:
        report["claude_md_note"] = (
            "CLAUDE.md already existed, so it was not added to .git/info/exclude."
        )

    report["exclude_added"] = _append_exclude_lines(exclude_path, lines)
    return report


def apply_setup(
    target: Path, repo: Path, base_url: str, model: str
) -> dict[str, Any]:
    target = target.resolve()
    repo = repo.resolve()
    if not target.is_dir():
        raise SetupError(f"target directory does not exist: {target}")
    if not (repo / "pyproject.toml").is_file() or not (repo / "templates" / ".mcp.json").is_file():
        raise SetupError(
            f"{repo} does not look like a claude-delegate-openweight-dev checkout"
        )

    mcp_status = merge_mcp_json(target, repo, base_url, model)
    settings_status = merge_settings_local(target, repo)
    claude_status = merge_claude_md(target, repo)
    git_report = update_git_exclude(target, claude_status)
    return {
        "target": str(target),
        "repo": str(repo),
        "base_url": base_url,
        "model": model,
        "mcp_json": mcp_status,
        "settings_local": settings_status,
        "claude_md": claude_status,
        "git": git_report,
    }


def format_report(report: dict[str, Any]) -> str:
    git = report["git"]
    lines = [
        "Open-weight delegation setup complete.",
        f"Target project: {report['target']}",
        f"Delegate checkout: {report['repo']}",
        f"Endpoint: {report['base_url']}",
        f"Served model: {report['model']}",
        f".mcp.json: {report['mcp_json']}",
        f".claude/settings.local.json: {report['settings_local']}",
        f"CLAUDE.md: {report['claude_md']}",
        git["claude_md_note"],
    ]
    if git["git_repo"]:
        added = git["exclude_added"]
        if added:
            lines.append("Added to .git/info/exclude: " + ", ".join(added))
        else:
            lines.append(".git/info/exclude already contained the required paths.")
    lines.extend(
        [
            "",
            "IMPORTANT: Claude Code only reads .mcp.json and .claude/settings.local.json "
            "at session startup. Exit and restart `claude` in this project directory "
            "for the delegation MCP server and the Edit/Write/Agent deny rules to become "
            "active. After the restart, run delegate_health as the first check.",
        ]
    )
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install open-weight Claude Code delegation into a target project."
    )
    parser.add_argument("--target", required=True, help="Target project directory")
    parser.add_argument("--repo", required=True, help="claude-delegate-openweight-dev checkout")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = apply_setup(
            Path(args.target),
            Path(args.repo),
            args.base_url.rstrip("/"),
            args.model,
        )
    except SetupError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
