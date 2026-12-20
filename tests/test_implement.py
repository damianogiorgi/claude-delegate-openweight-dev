"""delegate_implement command construction, timeout, failure, resume, and git capture."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.implement import (
    capture_git_diff_shortstat,
    capture_git_diff_stat,
    run_delegate_implement,
)
from claude_delegate_openweight.server import delegate_implement

WORKER_JSON = json.dumps(
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "num_turns": 2,
        "result": "implemented parser",
        "session_id": "sess-abc",
        "usage": {
            "input_tokens": 11,
            "output_tokens": 7,
            "cache_read_input_tokens": 100,
            "cache_creation_input_tokens": 20,
        },
    }
)


class FakeProc:
    def __init__(
        self,
        *,
        stdout: str = WORKER_JSON,
        stderr: str = "",
        returncode: int = 0,
        timeout: bool = False,
    ) -> None:
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode
        self._timeout = timeout
        self.killed = False
        self.pid = 4242

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        if self._timeout and timeout is not None:
            raise subprocess.TimeoutExpired(cmd="claude", timeout=timeout)
        return self._stdout, self._stderr

    def poll(self) -> int | None:
        return None if self._timeout and not self.killed else self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9
        self._timeout = False

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode


def _git_runner_factory(diff_stat: str, untracked: str = "", shortstat: str = "") -> Any:
    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["git", "rev-parse"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="true\n", stderr="")
        if cmd[:3] == ["git", "diff", "--stat"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=diff_stat, stderr="")
        if cmd[:3] == ["git", "diff", "--shortstat"]:
            summary = shortstat or diff_stat
            return subprocess.CompletedProcess(cmd, 0, stdout=summary, stderr="")
        if cmd[:2] == ["git", "ls-files"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=untracked, stderr="")
        raise AssertionError(f"unexpected git command: {cmd}")

    return run


def _unknown_version(_claude_bin: str) -> None:
    return None


def test_implement_constructs_isolated_command_and_env(
    config: DelegateConfig, parent_env: dict[str, str], tmp_path: Path
) -> None:
    captured: dict[str, Any] = {}

    def popen(command: list[str], **kwargs: Any) -> FakeProc:
        captured["command"] = command
        captured["env"] = kwargs["env"]
        captured["cwd"] = kwargs["cwd"]
        return FakeProc()

    result = run_delegate_implement(
        "Implement parse_args",
        config=config,
        target_files=["src/cli.py"],
        working_dir=str(tmp_path),
        max_turns=3,
        parent_environ=parent_env,
        popen=popen,
        git_run=_git_runner_factory(" src/cli.py | 4 ++--\n", shortstat=" 1 file changed, 2 insertions(+), 2 deletions(-)\n"),
        version_probe=_unknown_version,
    )

    command = captured["command"]
    env = captured["env"]
    assert command[0] == "claude"
    assert command[1] == "-p"
    assert "Implement parse_args" in command[2]
    assert "src/cli.py" in command[2]
    assert command[command.index("--model") + 1] == "qwen4"
    assert command[command.index("--allowedTools") + 1] == config.allowed_tools
    assert command[command.index("--permission-mode") + 1] == "acceptEdits"
    assert command[command.index("--max-turns") + 1] == "3"
    assert command[command.index("--output-format") + 1] == "json"
    assert "--settings" in command
    assert captured["cwd"] == str(tmp_path.resolve())

    worker_home = (tmp_path / ".delegate" / "worker-home").resolve()
    assert worker_home.is_dir()
    assert env["CLAUDE_CONFIG_DIR"] == str(worker_home)
    assert env["CLAUDE_CONFIG_DIR"] != parent_env["CLAUDE_CONFIG_DIR"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert "CLAUDECODE" not in env
    assert env["ANTHROPIC_BASE_URL"] == config.base_url
    assert env["ANTHROPIC_AUTH_TOKEN"] == "dummy"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_FABLE_MODEL"] == "qwen4"
    assert env["CLAUDE_CODE_SUBAGENT_MODEL"] == "qwen4"
    assert env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"] == "1"

    assert result["ok"] is True
    assert result["fallback"] is False
    assert result["exit_code"] == 0
    assert result["session_id"] == "sess-abc"
    assert result["result"] == "implemented parser"
    assert "src/cli.py" in (result["git_diff_stat"] or "")
    assert result["elapsed_seconds"] >= 0
    metrics_path = tmp_path / ".delegate" / "runs.jsonl"
    assert metrics_path.is_file()
    record = json.loads(metrics_path.read_text(encoding="utf-8").splitlines()[0])
    assert record["session_id"] == "sess-abc"
    assert record["resumed"] is False
    assert record["input_tokens"] == 11
    assert record["cache_read_input_tokens"] == 100
    assert "file changed" in (record["git_diff_shortstat"] or "")
    dumped = json.dumps(record)
    assert "dummy" not in dumped
    assert "Implement parse_args" not in dumped
    assert "sk-ant" not in dumped


def test_resume_session_id_is_forwarded(
    config: DelegateConfig, parent_env: dict[str, str], tmp_path: Path
) -> None:
    captured: dict[str, Any] = {}

    def popen(command: list[str], **kwargs: Any) -> FakeProc:
        captured["command"] = command
        return FakeProc()

    result = run_delegate_implement(
        "Fix the failing test",
        config=config,
        working_dir=str(tmp_path),
        resume_session_id="sess-abc",
        parent_environ=parent_env,
        popen=popen,
        git_run=_git_runner_factory(""),
        version_probe=_unknown_version,
    )
    command = captured["command"]
    assert command[command.index("--resume") + 1] == "sess-abc"
    assert result["resumed"] is True
    record = json.loads((tmp_path / ".delegate" / "runs.jsonl").read_text(encoding="utf-8"))
    assert record["resumed"] is True


def test_timeout_kills_worker_and_does_not_fallback(
    config: DelegateConfig, parent_env: dict[str, str], tmp_path: Path
) -> None:
    proc = FakeProc(timeout=True, stdout="partial")
    launches = {"count": 0}

    def popen(command: list[str], **kwargs: Any) -> FakeProc:
        launches["count"] += 1
        # A fallback would point at Anthropic or restore the API key.
        assert kwargs["env"]["ANTHROPIC_BASE_URL"] == config.base_url
        assert "ANTHROPIC_API_KEY" not in kwargs["env"]
        return proc

    short = DelegateConfig(
        base_url=config.base_url,
        model=config.model,
        auth_token=config.auth_token,
        allowed_tools=config.allowed_tools,
        timeout_seconds=1,
        max_turns=None,
        claude_bin=config.claude_bin,
        permission_mode="acceptEdits",
        permission_prompts="off",
        metrics_file=".delegate/runs.jsonl",
    )
    result = run_delegate_implement(
        "Long task",
        config=short,
        working_dir=str(tmp_path),
        parent_environ=parent_env,
        popen=popen,
        git_run=_git_runner_factory(""),
        version_probe=_unknown_version,
    )
    assert launches["count"] == 1
    assert proc.killed is True
    assert result["ok"] is False
    assert result["timed_out"] is True
    assert result["fallback"] is False
    assert "timed out" in (result["error"] or "")
    assert "Anthropic" in (result["error"] or "")


def test_nonzero_exit_does_not_retry_or_fallback(
    config: DelegateConfig, parent_env: dict[str, str], tmp_path: Path
) -> None:
    launches = {"count": 0}

    def popen(command: list[str], **kwargs: Any) -> FakeProc:
        launches["count"] += 1
        assert kwargs["env"]["ANTHROPIC_BASE_URL"] != "https://api.anthropic.com"
        return FakeProc(stdout="", stderr="backend exploded", returncode=2)

    result = run_delegate_implement(
        "Broken task",
        config=config,
        working_dir=str(tmp_path),
        parent_environ=parent_env,
        popen=popen,
        git_run=_git_runner_factory(" README.md | 1 +\n"),
        version_probe=_unknown_version,
    )
    assert launches["count"] == 1
    assert result["ok"] is False
    assert result["exit_code"] == 2
    assert result["fallback"] is False
    assert "backend exploded" in result["stderr"]
    assert "will not retry against Anthropic" in (result["error"] or "")
    assert "README.md" in (result["git_diff_stat"] or "")


def test_git_diff_stat_capture_includes_untracked(tmp_path: Path) -> None:
    stat = capture_git_diff_stat(
        tmp_path,
        run=_git_runner_factory(" src/app.py | 2 +-\n", untracked="notes.txt\n"),
    )
    assert stat is not None
    assert "src/app.py" in stat
    assert "Untracked files:" in stat
    assert "notes.txt" in stat


def test_git_diff_shortstat_capture(tmp_path: Path) -> None:
    stat = capture_git_diff_shortstat(
        tmp_path,
        run=_git_runner_factory("", shortstat=" 2 files changed, 3 insertions(+)\n"),
    )
    assert stat is not None
    assert "2 files changed" in stat


def test_git_diff_stat_returns_none_outside_repo(tmp_path: Path) -> None:
    def run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 128, stdout="", stderr="not a git repo")

    assert capture_git_diff_stat(tmp_path, run=run) is None
    assert capture_git_diff_shortstat(tmp_path, run=run) is None


def test_missing_claude_binary_is_reported(
    config: DelegateConfig, parent_env: dict[str, str], tmp_path: Path
) -> None:
    def popen(command: list[str], **kwargs: object) -> FakeProc:
        raise FileNotFoundError("claude")

    result = run_delegate_implement(
        "Anything",
        config=config,
        working_dir=str(tmp_path),
        parent_environ=parent_env,
        popen=popen,
        git_run=_git_runner_factory(""),
        version_probe=_unknown_version,
    )
    assert result["ok"] is False
    assert result["fallback"] is False
    assert "not found" in (result["error"] or "")


def test_metrics_can_be_disabled(
    config: DelegateConfig, parent_env: dict[str, str], tmp_path: Path
) -> None:
    disabled = DelegateConfig(
        base_url=config.base_url,
        model=config.model,
        auth_token=config.auth_token,
        allowed_tools=config.allowed_tools,
        timeout_seconds=config.timeout_seconds,
        max_turns=None,
        claude_bin=config.claude_bin,
        permission_mode="acceptEdits",
        permission_prompts="off",
        metrics_file=None,
    )

    def popen(command: list[str], **kwargs: Any) -> FakeProc:
        return FakeProc()

    result = run_delegate_implement(
        "No metrics",
        config=disabled,
        working_dir=str(tmp_path),
        parent_environ=parent_env,
        popen=popen,
        git_run=_git_runner_factory(""),
        version_probe=_unknown_version,
    )
    assert result["ok"] is True
    assert result["metrics_file"] is None
    assert not (tmp_path / ".delegate" / "runs.jsonl").exists()


def test_delegate_implement_tool_serializes_result(
    monkeypatch: pytest.MonkeyPatch, config: DelegateConfig, tmp_path: Path
) -> None:
    monkeypatch.setattr("claude_delegate_openweight.server.load_config", lambda: config)
    captured: dict[str, Any] = {}

    def fake_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "ok": False,
            "fallback": False,
            "exit_code": 1,
            "git_diff_stat": " file.py | 1 +",
            "session_id": "sess-xyz",
        }

    monkeypatch.setattr(
        "claude_delegate_openweight.server.run_delegate_implement",
        fake_run,
    )
    payload = json.loads(
        delegate_implement(
            "Patch file.py",
            working_dir=str(tmp_path),
            resume_session_id="sess-prev",
        )
    )
    assert payload["ok"] is False
    assert payload["fallback"] is False
    assert "file.py" in payload["git_diff_stat"]
    assert captured["resume_session_id"] == "sess-prev"
