"""Worker environment isolation and command construction."""

from __future__ import annotations

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.isolation import (
    build_claude_command,
    build_worker_env,
    build_worker_prompt,
)


def test_strips_api_key_and_nested_guards(
    config: DelegateConfig, parent_env: dict[str, str]
) -> None:
    env = build_worker_env(parent_env, config)
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDECODE" not in env
    assert "CLAUDE_CODE_CHILD_SESSION" not in env
    assert "CLAUDE_CODE_ENTRYPOINT" not in env
    # Parent mapping is not mutated.
    assert parent_env["ANTHROPIC_API_KEY"] == "sk-ant-should-be-stripped"
    assert parent_env["CLAUDECODE"] == "1"


def test_sets_base_url_token_and_all_model_aliases(
    config: DelegateConfig, parent_env: dict[str, str]
) -> None:
    env = build_worker_env(parent_env, config)
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8000"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "dummy"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "qwen4"
    assert env["ANTHROPIC_MODEL"] == "qwen4"
    assert env["UNRELATED"] == "keep-me"
    assert env["ANTHROPIC_BASE_URL"] != "https://api.anthropic.com"


def test_command_construction_includes_model_tools_and_permission(
    config: DelegateConfig,
) -> None:
    prompt = build_worker_prompt("Fix the parser", target_files=["src/parser.py"])
    command = build_claude_command(config, prompt, max_turns=4)
    assert command[0] == "claude"
    assert command[1] == "-p"
    assert "Fix the parser" in command[2]
    assert "src/parser.py" in command[2]
    assert command[command.index("--model") + 1] == "qwen4"
    assert command[command.index("--allowedTools") + 1] == "Read,Edit,Write,Glob,Grep,Bash"
    assert command[command.index("--permission-mode") + 1] == "dontAsk"
    assert command[command.index("--max-turns") + 1] == "4"
    assert "--output-format" in command


def test_command_omits_max_turns_when_unset(config: DelegateConfig) -> None:
    command = build_claude_command(config, "Do the thing")
    assert "--max-turns" not in command


def test_command_uses_config_max_turns(config: DelegateConfig) -> None:
    configured = DelegateConfig(
        base_url=config.base_url,
        model=config.model,
        auth_token=config.auth_token,
        allowed_tools=config.allowed_tools,
        timeout_seconds=config.timeout_seconds,
        max_turns=9,
        claude_bin=config.claude_bin,
    )
    command = build_claude_command(configured, "Do the thing")
    assert command[command.index("--max-turns") + 1] == "9"
