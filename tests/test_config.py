"""Configuration loading tests."""

from __future__ import annotations

import pytest

from claude_delegate_openweight.config import load_config


def test_defaults(clean_delegate_env: None) -> None:
    config = load_config({})
    assert config.base_url == "http://127.0.0.1:8000"
    assert config.model == "qwen4"
    assert config.auth_token == "dummy"
    assert config.allowed_tools == "Read,Edit,Write,Glob,Grep,Bash"
    assert config.timeout_seconds == 300
    assert config.max_turns is None
    assert config.claude_bin == "claude"
    assert config.models_url == "http://127.0.0.1:8000/v1/models"
    assert config.messages_url == "http://127.0.0.1:8000/v1/messages"
    assert config.permission_mode == "acceptEdits"
    assert config.permission_prompts == "auto"
    assert config.claude_config_dir is None
    assert config.max_context_tokens is None
    assert config.metrics_file == ".delegate/runs.jsonl"
    assert config.resolved_worker_settings_path().is_file()


def test_env_overrides_and_strips_slash(clean_delegate_env: None) -> None:
    config = load_config(
        {
            "DELEGATE_BASE_URL": "http://127.0.0.1:9000/",
            "DELEGATE_MODEL": "local-coder",
            "DELEGATE_AUTH_TOKEN": "token-1",
            "DELEGATE_ALLOWED_TOOLS": "Read,Edit",
            "DELEGATE_TIMEOUT_SECONDS": "12",
            "DELEGATE_MAX_TURNS": "7",
            "DELEGATE_CLAUDE_BIN": "/opt/claude",
            "DELEGATE_PERMISSION_MODE": "dontAsk",
            "DELEGATE_PERMISSION_PROMPTS": "none",
            "DELEGATE_CLAUDE_CONFIG_DIR": "/tmp/worker-home",
            "DELEGATE_WORKER_SETTINGS": "/tmp/worker-settings.json",
            "DELEGATE_MAX_CONTEXT_TOKENS": "65536",
            "DELEGATE_METRICS_FILE": "/tmp/runs.jsonl",
            "DELEGATE_HEALTH_PROBE_TIMEOUT_SECONDS": "45",
        }
    )
    assert config.base_url == "http://127.0.0.1:9000"
    assert config.models_url == "http://127.0.0.1:9000/v1/models"
    assert config.model == "local-coder"
    assert config.auth_token == "token-1"
    assert config.allowed_tools == "Read,Edit"
    assert config.timeout_seconds == 12
    assert config.max_turns == 7
    assert config.claude_bin == "/opt/claude"
    assert config.permission_mode == "dontAsk"
    assert config.permission_prompts == "none"
    assert config.claude_config_dir == "/tmp/worker-home"
    assert config.worker_settings_path == "/tmp/worker-settings.json"
    assert config.max_context_tokens == 65536
    assert config.metrics_file == "/tmp/runs.jsonl"
    assert config.health_probe_timeout_seconds == 45.0


def test_invalid_timeout_fails_fast(clean_delegate_env: None) -> None:
    with pytest.raises(ValueError, match="DELEGATE_TIMEOUT_SECONDS"):
        load_config({"DELEGATE_TIMEOUT_SECONDS": "nope"})
    with pytest.raises(ValueError, match="positive"):
        load_config({"DELEGATE_TIMEOUT_SECONDS": "0"})


def test_auto_permission_mode_is_rejected(clean_delegate_env: None) -> None:
    with pytest.raises(ValueError, match="server-side classifier"):
        load_config({"DELEGATE_PERMISSION_MODE": "auto"})


def test_metrics_can_be_disabled(clean_delegate_env: None) -> None:
    config = load_config({"DELEGATE_METRICS_FILE": "off"})
    assert config.metrics_file is None
