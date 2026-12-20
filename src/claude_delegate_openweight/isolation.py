"""Worker environment isolation and Claude CLI command construction.

The orchestrator Claude Code session (typically a Pro/Max login) must keep
talking to Anthropic. Only the nested ``claude -p`` worker is pointed at the
open-weight backend. Isolation is applied to a *copy* of the environment so
the parent process is never mutated.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable, Mapping

from claude_delegate_openweight.config import (
    DEFAULT_CLAUDE_CONFIG_DIRNAME,
    PERMISSION_PROMPTS_MIN_VERSION,
    DelegateConfig,
)

# Nested Claude Code sessions refuse to start, or behave as a child of the
# orchestrator, when these guards are inherited.
NESTED_SESSION_GUARD_VARS = (
    "CLAUDECODE",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_ENTRYPOINT",
)

# Claude Code treats a present ANTHROPIC_API_KEY as API-billing auth and warns
# about an "Auth conflict" when a Pro/Max login is also active. The worker
# must never see this key: it would bill Anthropic and could ignore the
# open-weight base URL. CLAUDE_CODE_OAUTH_TOKEN is the claude.ai login token
# and must likewise stay off the isolated worker.
STRIPPED_WORKER_VARS = (
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_OAUTH_TOKEN",
) + NESTED_SESSION_GUARD_VARS

MODEL_ALIAS_VARS = (
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
)

NO_PROXY_HOSTS = ("localhost", "127.0.0.1")
VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")

VersionProbe = Callable[[str], tuple[int, int, int] | None]


def _merge_no_proxy(existing: str | None) -> str:
    parts = [item.strip() for item in (existing or "").split(",") if item.strip()]
    seen = {item.lower() for item in parts}
    for host in NO_PROXY_HOSTS:
        if host.lower() not in seen:
            parts.append(host)
            seen.add(host.lower())
    return ",".join(parts)


def resolve_claude_config_dir(config: DelegateConfig, working_dir: Path) -> Path:
    """Return the dedicated worker CLAUDE_CONFIG_DIR, creating it if needed."""

    raw = config.claude_config_dir or DEFAULT_CLAUDE_CONFIG_DIRNAME
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = working_dir / path
    resolved = path.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def resolve_worker_settings_path(config: DelegateConfig, working_dir: Path) -> Path:
    path = config.resolved_worker_settings_path()
    if not path.is_absolute():
        path = (working_dir / path).resolve()
    else:
        path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(
            f"Worker settings file not found: {path}. "
            "Set DELEGATE_WORKER_SETTINGS to a readable JSON file."
        )
    return path


def parse_claude_version(text: str) -> tuple[int, int, int] | None:
    match = VERSION_RE.search(text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def probe_claude_version(claude_bin: str) -> tuple[int, int, int] | None:
    """Return the installed Claude Code version, or None if it cannot be read."""

    try:
        completed = subprocess.run(
            [claude_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    blob = f"{completed.stdout or ''}\n{completed.stderr or ''}"
    return parse_claude_version(blob)


def resolve_permission_prompts(
    config: DelegateConfig,
    *,
    version: tuple[int, int, int] | None = None,
    probe: VersionProbe | None = None,
) -> str | None:
    """Decide whether to pass ``--permission-prompts`` and with which value.

    ``auto`` (the default) adds ``--permission-prompts none`` only when the
    installed Claude Code is v2.1.259 or later. Older CLIs reject that flag,
    so auto-detect keeps them working. ``off`` never passes the flag.
    ``none`` / ``host`` always pass the flag and require v2.1.259+.
    """

    setting = config.permission_prompts
    if setting == "off":
        return None
    if setting in {"none", "host"}:
        return setting
    detected = version
    if detected is None:
        probe_fn = probe or probe_claude_version
        detected = probe_fn(config.claude_bin)
    if detected is not None and detected >= PERMISSION_PROMPTS_MIN_VERSION:
        return "none"
    return None


def build_worker_env(
    parent_environ: Mapping[str, str],
    config: DelegateConfig,
    *,
    claude_config_dir: str | Path | None = None,
) -> dict[str, str]:
    """Return an isolated environment for the open-weight ``claude -p`` worker."""

    env = dict(parent_environ)
    for key in STRIPPED_WORKER_VARS:
        env.pop(key, None)

    env["ANTHROPIC_BASE_URL"] = config.base_url
    env["ANTHROPIC_AUTH_TOKEN"] = config.auth_token
    env["ANTHROPIC_MODEL"] = config.model
    for key in MODEL_ALIAS_VARS:
        env[key] = config.model
    env["CLAUDE_CODE_SUBAGENT_MODEL"] = config.model
    env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"] = "1"
    env["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"] = "1"
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env["NO_PROXY"] = _merge_no_proxy(env.get("NO_PROXY"))
    env["no_proxy"] = _merge_no_proxy(env.get("no_proxy"))
    if claude_config_dir is not None:
        env["CLAUDE_CONFIG_DIR"] = str(claude_config_dir)
    elif config.claude_config_dir:
        env["CLAUDE_CONFIG_DIR"] = str(Path(config.claude_config_dir).expanduser())
    if config.max_context_tokens is not None:
        env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] = str(config.max_context_tokens)
    else:
        env.pop("CLAUDE_CODE_MAX_CONTEXT_TOKENS", None)
    return env


def build_worker_prompt(
    task: str,
    target_files: list[str] | None = None,
    working_dir: str | None = None,
) -> str:
    """Build a bounded implementation brief for the headless worker."""

    lines = [
        "You are an isolated implementation worker running against an open-weight model.",
        "Implement the task below in the current working directory.",
        "Do not ask questions. Do not call Anthropic APIs. Do not change git remotes.",
        "Do not commit, push, reset, rebase, stash, checkout, or switch git branches.",
        "Prefer editing the listed target files when they are provided.",
        "When finished, summarize the files you changed.",
        "",
        "TASK:",
        task.strip(),
    ]
    if working_dir:
        lines.extend(["", f"WORKING DIRECTORY: {working_dir}"])
    if target_files:
        lines.extend(["", "TARGET FILES:"])
        lines.extend(f"- {path}" for path in target_files)
    return "\n".join(lines)


def build_claude_command(
    config: DelegateConfig,
    prompt: str,
    *,
    max_turns: int | None = None,
    resume_session_id: str | None = None,
    worker_settings_path: str | Path | None = None,
    permission_prompts: str | None = None,
    claude_version: tuple[int, int, int] | None = None,
    version_probe: VersionProbe | None = None,
) -> list[str]:
    """Construct the headless ``claude -p`` argv. Never uses a shell."""

    turns = max_turns if max_turns is not None else config.max_turns
    settings_path = (
        Path(worker_settings_path)
        if worker_settings_path is not None
        else config.resolved_worker_settings_path()
    )
    prompts_flag = permission_prompts
    if prompts_flag is None:
        prompts_flag = resolve_permission_prompts(
            config, version=claude_version, probe=version_probe
        )

    command = [
        config.claude_bin,
        "-p",
        prompt,
        "--model",
        config.model,
        "--allowedTools",
        config.allowed_tools,
        "--permission-mode",
        config.permission_mode,
        "--output-format",
        "json",
        "--settings",
        str(settings_path),
        "--setting-sources",
        "user",
        "--strict-mcp-config",
        "--bare",
    ]
    if prompts_flag:
        command.extend(["--permission-prompts", prompts_flag])
    if resume_session_id:
        session_id = resume_session_id.strip()
        if not session_id:
            raise ValueError("resume_session_id must be a non-empty session identifier")
        command.extend(["--resume", session_id])
    if turns is not None:
        if turns <= 0:
            raise ValueError(f"max_turns must be a positive integer, got {turns}")
        command.extend(["--max-turns", str(turns)])
    return command
