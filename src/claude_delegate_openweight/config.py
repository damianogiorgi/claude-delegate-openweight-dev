"""Environment-driven configuration for the delegate MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_MODEL = "qwen4"
DEFAULT_AUTH_TOKEN = "dummy"
DEFAULT_ALLOWED_TOOLS = "Read,Edit,Write,Glob,Grep,Bash"
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_CLAUDE_BIN = "claude"
DEFAULT_HEALTH_TIMEOUT_SECONDS = 5.0
DEFAULT_PERMISSION_MODE = "dontAsk"


def _strip_trailing_slash(url: str) -> str:
    return url.rstrip("/")


def _parse_positive_int(raw: str | None, *, name: str, default: int | None) -> int | None:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value}")
    return value


@dataclass(frozen=True)
class DelegateConfig:
    """Resolved runtime configuration. Secrets stay in this object, never in logs."""

    base_url: str
    model: str
    auth_token: str
    allowed_tools: str
    timeout_seconds: int
    max_turns: int | None
    claude_bin: str
    health_timeout_seconds: float = DEFAULT_HEALTH_TIMEOUT_SECONDS
    permission_mode: str = DEFAULT_PERMISSION_MODE

    @property
    def models_url(self) -> str:
        return f"{self.base_url}/v1/models"


def load_config(environ: Mapping[str, str] | None = None) -> DelegateConfig:
    """Load configuration from environment variables.

    Unset variables fall back to the documented defaults. Invalid numeric
    values raise ``ValueError`` so misconfiguration fails fast.
    """

    env = os.environ if environ is None else environ
    timeout = _parse_positive_int(
        env.get("DELEGATE_TIMEOUT_SECONDS"),
        name="DELEGATE_TIMEOUT_SECONDS",
        default=DEFAULT_TIMEOUT_SECONDS,
    )
    assert timeout is not None
    max_turns = _parse_positive_int(
        env.get("DELEGATE_MAX_TURNS"),
        name="DELEGATE_MAX_TURNS",
        default=None,
    )
    base_url = _strip_trailing_slash(env.get("DELEGATE_BASE_URL") or DEFAULT_BASE_URL)
    model = (env.get("DELEGATE_MODEL") or DEFAULT_MODEL).strip()
    if not model:
        raise ValueError("DELEGATE_MODEL must be a non-empty model identifier")
    allowed_tools = (env.get("DELEGATE_ALLOWED_TOOLS") or DEFAULT_ALLOWED_TOOLS).strip()
    if not allowed_tools:
        raise ValueError("DELEGATE_ALLOWED_TOOLS must list at least one tool")
    claude_bin = (env.get("DELEGATE_CLAUDE_BIN") or DEFAULT_CLAUDE_BIN).strip()
    if not claude_bin:
        raise ValueError("DELEGATE_CLAUDE_BIN must be a non-empty executable name or path")
    auth_token = env.get("DELEGATE_AUTH_TOKEN")
    if auth_token is None or auth_token == "":
        auth_token = DEFAULT_AUTH_TOKEN
    return DelegateConfig(
        base_url=base_url,
        model=model,
        auth_token=auth_token,
        allowed_tools=allowed_tools,
        timeout_seconds=timeout,
        max_turns=max_turns,
        claude_bin=claude_bin,
    )
