"""Run an isolated headless Claude Code worker against the open-weight backend."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.isolation import (
    VersionProbe,
    build_claude_command,
    build_worker_env,
    build_worker_prompt,
    resolve_claude_config_dir,
    resolve_permission_prompts,
    resolve_worker_settings_path,
)
from claude_delegate_openweight.metrics import (
    append_metrics_record,
    build_metrics_record,
    resolve_metrics_path,
)
from claude_delegate_openweight.worker_output import parse_worker_output

RunFn = Callable[..., subprocess.CompletedProcess[str]]

MAX_CAPTURE_CHARS = 80_000


def _truncate(text: str, limit: int = MAX_CAPTURE_CHARS) -> str:
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return text[:limit] + f"\n...[truncated {omitted} characters]..."


def resolve_working_dir(working_dir: str | None) -> Path:
    path = Path(working_dir).expanduser() if working_dir else Path.cwd()
    resolved = path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"working_dir does not exist: {resolved}")
    if not resolved.is_dir():
        raise NotADirectoryError(f"working_dir is not a directory: {resolved}")
    return resolved


def _git_probe(working_dir: Path, runner: RunFn) -> bool:
    try:
        probe = runner(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(working_dir),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return probe.returncode == 0 and probe.stdout.strip() == "true"


def capture_git_diff_stat(working_dir: Path, *, run: RunFn | None = None) -> str | None:
    """Return ``git diff --stat`` (including staged changes vs HEAD) when inside a repo."""

    runner = run or subprocess.run
    if not _git_probe(working_dir, runner):
        return None

    diff = runner(
        ["git", "diff", "--stat", "HEAD"],
        cwd=str(working_dir),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    untracked = runner(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=str(working_dir),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    parts: list[str] = []
    stat = (diff.stdout or "").strip()
    if stat:
        parts.append(stat)
    extras = [line for line in (untracked.stdout or "").splitlines() if line.strip()]
    if extras:
        parts.append("Untracked files:")
        parts.extend(f" {name}" for name in extras)
    if not parts:
        return "(no git changes)"
    return "\n".join(parts)


def capture_git_diff_shortstat(working_dir: Path, *, run: RunFn | None = None) -> str | None:
    """Return ``git diff --shortstat HEAD`` when inside a repo."""

    runner = run or subprocess.run
    if not _git_probe(working_dir, runner):
        return None
    diff = runner(
        ["git", "diff", "--shortstat", "HEAD"],
        cwd=str(working_dir),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    stat = (diff.stdout or "").strip()
    return stat or "(no git changes)"


def _kill_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def _write_metrics(
    *,
    config: DelegateConfig,
    cwd: Path,
    session_id: str | None,
    resumed: bool,
    duration_sec: float,
    exit_code: int | None,
    is_error: bool,
    num_turns: int | None,
    usage: Mapping[str, Any] | None,
    git_diff_shortstat: str | None,
) -> str | None:
    path = resolve_metrics_path(config, cwd)
    if path is None:
        return None
    record = build_metrics_record(
        config=config,
        session_id=session_id,
        resumed=resumed,
        duration_sec=duration_sec,
        exit_code=exit_code,
        is_error=is_error,
        num_turns=num_turns,
        usage=usage,
        git_diff_shortstat=git_diff_shortstat,
    )
    try:
        append_metrics_record(path, record)
    except OSError:
        return None
    return str(path)


def run_delegate_implement(
    task: str,
    *,
    config: DelegateConfig,
    target_files: list[str] | None = None,
    working_dir: str | None = None,
    max_turns: int | None = None,
    resume_session_id: str | None = None,
    parent_environ: Mapping[str, str] | None = None,
    popen: Callable[..., subprocess.Popen[str]] | None = None,
    git_run: RunFn | None = None,
    version_probe: VersionProbe | None = None,
) -> dict[str, Any]:
    """Spawn ``claude -p`` with a locked-down env. Never retries against Anthropic."""

    if not task or not task.strip():
        raise ValueError("task must be a non-empty implementation brief")
    if resume_session_id is not None and not str(resume_session_id).strip():
        raise ValueError("resume_session_id must be a non-empty session identifier")

    cwd = resolve_working_dir(working_dir)
    claude_config_dir = resolve_claude_config_dir(config, cwd)
    worker_settings = resolve_worker_settings_path(config, cwd)
    prompt = build_worker_prompt(task, target_files=target_files, working_dir=str(cwd))
    permission_prompts = resolve_permission_prompts(config, probe=version_probe)
    command = build_claude_command(
        config,
        prompt,
        max_turns=max_turns,
        resume_session_id=resume_session_id,
        worker_settings_path=worker_settings,
        permission_prompts=permission_prompts or "",
        version_probe=version_probe,
    )
    env = build_worker_env(
        parent_environ if parent_environ is not None else os.environ,
        config,
        claude_config_dir=claude_config_dir,
    )

    launcher = popen or subprocess.Popen
    started = time.perf_counter()
    timed_out = False
    stdout = ""
    stderr = ""
    exit_code: int | None = None
    error: str | None = None
    resumed = bool(resume_session_id)

    try:
        proc = launcher(
            command,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError:
        elapsed = round(time.perf_counter() - started, 3)
        git_diff_stat = capture_git_diff_stat(cwd, run=git_run)
        git_diff_shortstat = capture_git_diff_shortstat(cwd, run=git_run)
        metrics_path = _write_metrics(
            config=config,
            cwd=cwd,
            session_id=None,
            resumed=resumed,
            duration_sec=elapsed,
            exit_code=None,
            is_error=True,
            num_turns=None,
            usage={},
            git_diff_shortstat=git_diff_shortstat,
        )
        return {
            "ok": False,
            "fallback": False,
            "timed_out": False,
            "exit_code": None,
            "elapsed_seconds": elapsed,
            "stdout": "",
            "stderr": "",
            "git_diff_stat": git_diff_stat,
            "git_diff_shortstat": git_diff_shortstat,
            "model": config.model,
            "base_url": config.base_url,
            "working_dir": str(cwd),
            "command": _public_command(command),
            "session_id": None,
            "resumed": resumed,
            "resume_session_id": resume_session_id,
            "claude_config_dir": str(claude_config_dir),
            "metrics_file": metrics_path,
            "error": (
                f"Claude Code CLI not found ({config.claude_bin!r}). "
                "Install Claude Code and/or set DELEGATE_CLAUDE_BIN. "
                "The delegate will not fall back to Anthropic or to direct orchestrator edits."
            ),
        }

    try:
        stdout, stderr = proc.communicate(timeout=config.timeout_seconds)
        exit_code = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process(proc)
        leftover_out, leftover_err = proc.communicate()
        stdout = leftover_out or ""
        stderr = leftover_err or ""
        exit_code = proc.returncode
        error = (
            f"Worker timed out after {config.timeout_seconds} seconds "
            f"(DELEGATE_TIMEOUT_SECONDS). Process was killed. "
            "No retry against Anthropic was attempted."
        )

    elapsed = round(time.perf_counter() - started, 3)
    parsed = parse_worker_output(stdout or "")
    git_diff_stat = capture_git_diff_stat(cwd, run=git_run)
    git_diff_shortstat = capture_git_diff_shortstat(cwd, run=git_run)
    parsed_error = bool(parsed.get("is_error")) if parsed.get("parsed") else False
    ok = (not timed_out) and exit_code == 0 and not parsed_error
    if error is None and not ok:
        error = (
            f"Worker exited with code {exit_code}. "
            "Inspect stdout/stderr and git diff. "
            "The delegate will not retry against Anthropic and the orchestrator "
            "must not silently edit files as a fallback."
        )

    session_id = parsed.get("session_id")
    metrics_path = _write_metrics(
        config=config,
        cwd=cwd,
        session_id=session_id,
        resumed=resumed,
        duration_sec=elapsed,
        exit_code=exit_code,
        is_error=(not ok),
        num_turns=parsed.get("num_turns"),
        usage=parsed.get("usage") or {},
        git_diff_shortstat=git_diff_shortstat,
    )

    result_text = parsed.get("result") if parsed.get("parsed") else None
    return {
        "ok": ok,
        "fallback": False,
        "timed_out": timed_out,
        "exit_code": exit_code,
        "elapsed_seconds": elapsed,
        "stdout": _truncate(stdout or ""),
        "stderr": _truncate(stderr or ""),
        "result": result_text,
        "git_diff_stat": git_diff_stat,
        "git_diff_shortstat": git_diff_shortstat,
        "model": config.model,
        "base_url": config.base_url,
        "working_dir": str(cwd),
        "command": _public_command(command),
        "session_id": session_id,
        "resumed": resumed,
        "resume_session_id": resume_session_id,
        "num_turns": parsed.get("num_turns"),
        "usage": parsed.get("usage") or {},
        "is_error": parsed.get("is_error") if parsed.get("parsed") else (not ok),
        "claude_config_dir": str(claude_config_dir),
        "metrics_file": metrics_path,
        "error": error,
    }


def _public_command(command: Sequence[str]) -> list[str]:
    """Return argv with the prompt shortened so tool results stay readable."""

    public = list(command)
    if len(public) >= 3 and public[1] == "-p":
        prompt = public[2]
        if len(prompt) > 240:
            public[2] = prompt[:240] + "...[truncated]"
    return public
