"""Worker environment isolation and Claude CLI command construction.

The orchestrator Claude Code session (typically a Pro/Max login) must keep
talking to Anthropic. Only the nested ``claude -p`` worker is pointed at the
open-weight backend. Isolation is applied to a *copy* of the environment so
the parent process is never mutated.
"""

from __future__ import annotations

from typing import Mapping

from claude_delegate_openweight.config import DelegateConfig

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
# open-weight base URL.
STRIPPED_WORKER_VARS = ("ANTHROPIC_API_KEY",) + NESTED_SESSION_GUARD_VARS

MODEL_ALIAS_VARS = (
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
)


def build_worker_env(
    parent_environ: Mapping[str, str],
    config: DelegateConfig,
) -> dict[str, str]:
    """Return an isolated environment for the open-weight ``claude -p`` worker."""

    env = dict(parent_environ)
    for key in STRIPPED_WORKER_VARS:
        env.pop(key, None)

    env["ANTHROPIC_BASE_URL"] = config.base_url
    env["ANTHROPIC_AUTH_TOKEN"] = config.auth_token
    for key in MODEL_ALIAS_VARS:
        env[key] = config.model
    # Keep the worker from inheriting a parent-level model pin that could
    # resolve back to an Anthropic model ID.
    env["ANTHROPIC_MODEL"] = config.model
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
) -> list[str]:
    """Construct the headless ``claude -p`` argv. Never uses a shell."""

    turns = max_turns if max_turns is not None else config.max_turns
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
        "text",
    ]
    if turns is not None:
        if turns <= 0:
            raise ValueError(f"max_turns must be a positive integer, got {turns}")
        command.extend(["--max-turns", str(turns)])
    return command
