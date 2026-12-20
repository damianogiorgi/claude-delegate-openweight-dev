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


def test_invalid_timeout_fails_fast(clean_delegate_env: None) -> None:
    with pytest.raises(ValueError, match="DELEGATE_TIMEOUT_SECONDS"):
        load_config({"DELEGATE_TIMEOUT_SECONDS": "nope"})
    with pytest.raises(ValueError, match="positive"):
        load_config({"DELEGATE_TIMEOUT_SECONDS": "0"})
