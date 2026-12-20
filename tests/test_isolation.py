"""Worker environment isolation and command construction."""

from __future__ import annotations

from pathlib import Path

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.isolation import (
    build_claude_command,
    build_worker_env,
    build_worker_prompt,
    parse_claude_version,
    resolve_claude_config_dir,
    resolve_permission_prompts,
)


def test_strips_api_key_oauth_and_nested_guards(
    config: DelegateConfig, parent_env: dict[str, str]
) -> None:
    env = build_worker_env(parent_env, config)
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert "CLAUDECODE" not in env
    assert "CLAUDE_CODE_CHILD_SESSION" not in env
    assert "CLAUDE_CODE_ENTRYPOINT" not in env
    # Parent mapping is not mutated.
    assert parent_env["ANTHROPIC_API_KEY"] == "sk-ant-should-be-stripped"
    assert parent_env["CLAUDECODE"] == "1"
    assert parent_env["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-should-be-stripped"


def test_sets_base_url_token_and_all_model_aliases(
    config: DelegateConfig, parent_env: dict[str, str]
) -> None:
    env = build_worker_env(parent_env, config, claude_config_dir="/tmp/worker-home")
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8000"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "dummy"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "qwen4"
    assert env["ANTHROPIC_DEFAULT_FABLE_MODEL"] == "qwen4"
    assert env["ANTHROPIC_MODEL"] == "qwen4"
    assert env["CLAUDE_CODE_SUBAGENT_MODEL"] == "qwen4"
    assert env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"] == "1"
    assert env["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"] == "1"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    assert env["CLAUDE_CONFIG_DIR"] == "/tmp/worker-home"
    assert env["UNRELATED"] == "keep-me"
    assert env["ANTHROPIC_BASE_URL"] != "https://api.anthropic.com"
    assert "localhost" in env["NO_PROXY"].split(",")
    assert "127.0.0.1" in env["NO_PROXY"].split(",")
    assert "example.internal" in env["NO_PROXY"].split(",")
    assert "localhost" in env["no_proxy"].split(",")
    assert "127.0.0.1" in env["no_proxy"].split(",")


def test_max_context_tokens_are_forwarded(
    config: DelegateConfig, parent_env: dict[str, str]
) -> None:
    configured = DelegateConfig(
        base_url=config.base_url,
        model=config.model,
        auth_token=config.auth_token,
        allowed_tools=config.allowed_tools,
        timeout_seconds=config.timeout_seconds,
        max_turns=None,
        claude_bin=config.claude_bin,
        max_context_tokens=131072,
        permission_prompts="off",
    )
    env = build_worker_env(parent_env, configured)
    assert env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "131072"


def test_dedicated_config_dir_is_created(config: DelegateConfig, tmp_path: Path) -> None:
    path = resolve_claude_config_dir(config, tmp_path)
    assert path == (tmp_path / ".delegate" / "worker-home").resolve()
    assert path.is_dir()
    assert path != Path.home() / ".claude"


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
    assert command[command.index("--permission-mode") + 1] == "acceptEdits"
    assert command[command.index("--max-turns") + 1] == "4"
    assert command[command.index("--output-format") + 1] == "json"
    assert "--settings" in command
    settings_path = Path(command[command.index("--settings") + 1])
    assert settings_path.is_file()
    assert command[command.index("--setting-sources") + 1] == "user"
    assert "--strict-mcp-config" in command
    assert "--bare" in command
    assert "--permission-prompts" not in command


def test_permission_prompts_none_when_version_supports_it(config: DelegateConfig) -> None:
    configured = DelegateConfig(
        base_url=config.base_url,
        model=config.model,
        auth_token=config.auth_token,
        allowed_tools=config.allowed_tools,
        timeout_seconds=config.timeout_seconds,
        max_turns=None,
        claude_bin=config.claude_bin,
        permission_mode="acceptEdits",
        permission_prompts="auto",
    )
    command = build_claude_command(
        configured, "Do the thing", claude_version=(2, 1, 259)
    )
    assert command[command.index("--permission-prompts") + 1] == "none"


def test_permission_prompts_omitted_on_older_cli(config: DelegateConfig) -> None:
    configured = DelegateConfig(
        base_url=config.base_url,
        model=config.model,
        auth_token=config.auth_token,
        allowed_tools=config.allowed_tools,
        timeout_seconds=config.timeout_seconds,
        max_turns=None,
        claude_bin=config.claude_bin,
        permission_prompts="auto",
    )
    assert resolve_permission_prompts(configured, version=(2, 1, 258)) is None
    command = build_claude_command(
        configured, "Do the thing", claude_version=(2, 1, 200)
    )
    assert "--permission-prompts" not in command


def test_resume_session_id_is_passed(config: DelegateConfig) -> None:
    command = build_claude_command(
        config, "Fix review comments", resume_session_id="sess-123"
    )
    assert command[command.index("--resume") + 1] == "sess-123"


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
        permission_mode=config.permission_mode,
        permission_prompts="off",
    )
    command = build_claude_command(configured, "Do the thing")
    assert command[command.index("--max-turns") + 1] == "9"


def test_parse_claude_version() -> None:
    assert parse_claude_version("2.1.259 (Claude Code)") == (2, 1, 259)
    assert parse_claude_version("no version here") is None
