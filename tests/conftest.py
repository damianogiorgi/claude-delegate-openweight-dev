"""Shared fixtures for delegate unit tests."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from claude_delegate_openweight.config import DelegateConfig


@pytest.fixture
def config() -> DelegateConfig:
    return DelegateConfig(
        base_url="http://127.0.0.1:8000",
        model="qwen4",
        auth_token="dummy",
        allowed_tools="Read,Edit,Write,Glob,Grep,Bash",
        timeout_seconds=300,
        max_turns=None,
        claude_bin="claude",
        health_timeout_seconds=5.0,
        permission_mode="acceptEdits",
        permission_prompts="off",
        metrics_file=".delegate/runs.jsonl",
    )


@pytest.fixture
def parent_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin"),
        "HOME": "/tmp/fake-home",
        "ANTHROPIC_API_KEY": "sk-ant-should-be-stripped",
        "CLAUDE_CODE_OAUTH_TOKEN": "oauth-should-be-stripped",
        "ANTHROPIC_AUTH_TOKEN": "parent-pro-max-token",
        "ANTHROPIC_BASE_URL": "https://api.anthropic.com",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_CHILD_SESSION": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-4-6",
        "ANTHROPIC_MODEL": "claude-opus-4-6",
        "NO_PROXY": "example.internal",
        "no_proxy": "example.internal",
        "CLAUDE_CONFIG_DIR": "/tmp/fake-home/.claude",
        "UNRELATED": "keep-me",
    }


@pytest.fixture
def clean_delegate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    keys = [
        "DELEGATE_BASE_URL",
        "DELEGATE_MODEL",
        "DELEGATE_AUTH_TOKEN",
        "DELEGATE_ALLOWED_TOOLS",
        "DELEGATE_TIMEOUT_SECONDS",
        "DELEGATE_MAX_TURNS",
        "DELEGATE_CLAUDE_BIN",
        "DELEGATE_PERMISSION_MODE",
        "DELEGATE_PERMISSION_PROMPTS",
        "DELEGATE_CLAUDE_CONFIG_DIR",
        "DELEGATE_WORKER_SETTINGS",
        "DELEGATE_MAX_CONTEXT_TOKENS",
        "DELEGATE_METRICS_FILE",
        "DELEGATE_HEALTH_TIMEOUT_SECONDS",
        "DELEGATE_HEALTH_PROBE_TIMEOUT_SECONDS",
    ]
    for key in keys:
        monkeypatch.delenv(key, raising=False)
    yield


@pytest.fixture
def unknown_claude_version() -> object:
    def probe(_claude_bin: str) -> None:
        return None

    return probe
