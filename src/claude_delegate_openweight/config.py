"""Environment-driven configuration for the delegate MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_MODEL = "qwen4"
DEFAULT_AUTH_TOKEN = "dummy"
DEFAULT_ALLOWED_TOOLS = "Read,Edit,Write,Glob,Grep,Bash"
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_CLAUDE_BIN = "claude"
DEFAULT_HEALTH_TIMEOUT_SECONDS = 5.0
DEFAULT_HEALTH_PROBE_TIMEOUT_SECONDS = 30.0
DEFAULT_PERMISSION_MODE = "acceptEdits"
DEFAULT_PERMISSION_PROMPTS = "auto"
DEFAULT_CLAUDE_CONFIG_DIRNAME = ".delegate/worker-home"
DEFAULT_METRICS_FILENAME = ".delegate/runs.jsonl"
MIN_RECOMMENDED_CONTEXT_TOKENS = 65536
PERMISSION_PROMPTS_MIN_VERSION = (2, 1, 259)

# ``auto`` relies on Anthropic's server-side classifier. An isolated
# open-weight worker never talks to that classifier, so auto mode is unsafe.
FORBIDDEN_PERMISSION_MODES = frozenset({"auto"})
ALLOWED_PERMISSION_MODES = frozenset(
    {"default", "acceptEdits", "plan", "dontAsk", "bypassPermissions", "manual"}
)
ALLOWED_PERMISSION_PROMPTS = frozenset({"auto", "none", "host", "off"})
METRICS_DISABLED_VALUES = frozenset({"", "0", "off", "false", "none", "disable", "disabled"})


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


def _parse_positive_float(raw: str | None, *, name: str, default: float) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive number, got {value}")
    return value


def default_worker_settings_path() -> Path:
    """Return the packaged default worker settings JSON path."""

    return Path(__file__).resolve().parent / "worker_settings.json"


def _normalize_permission_mode(raw: str | None) -> str:
    mode = (raw or DEFAULT_PERMISSION_MODE).strip() or DEFAULT_PERMISSION_MODE
    lowered = mode.lower()
    if lowered in FORBIDDEN_PERMISSION_MODES:
        raise ValueError(
            "DELEGATE_PERMISSION_MODE=auto must not be used on an isolated "
            "open-weight worker. Auto mode relies on Anthropic's server-side "
            "classifier, which this worker cannot reach. Use acceptEdits "
            "(the default) instead."
        )
    # Preserve the canonical Claude Code spelling when the caller used it.
    canonical = {item.lower(): item for item in ALLOWED_PERMISSION_MODES}
    if lowered not in canonical:
        allowed = ", ".join(sorted(ALLOWED_PERMISSION_MODES))
        raise ValueError(
            f"DELEGATE_PERMISSION_MODE must be one of: {allowed}. Got {mode!r}."
        )
    return canonical[lowered]


def _normalize_permission_prompts(raw: str | None) -> str:
    value = (raw or DEFAULT_PERMISSION_PROMPTS).strip().lower() or DEFAULT_PERMISSION_PROMPTS
    if value not in ALLOWED_PERMISSION_PROMPTS:
        allowed = ", ".join(sorted(ALLOWED_PERMISSION_PROMPTS))
        raise ValueError(
            f"DELEGATE_PERMISSION_PROMPTS must be one of: {allowed}. Got {raw!r}."
        )
    return value


def _normalize_metrics_file(raw: str | None) -> str | None:
    if raw is None:
        return DEFAULT_METRICS_FILENAME
    stripped = raw.strip()
    if stripped.lower() in METRICS_DISABLED_VALUES:
        return None
    return stripped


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
    health_probe_timeout_seconds: float = DEFAULT_HEALTH_PROBE_TIMEOUT_SECONDS
    permission_mode: str = DEFAULT_PERMISSION_MODE
    permission_prompts: str = DEFAULT_PERMISSION_PROMPTS
    claude_config_dir: str | None = None
    worker_settings_path: str | None = None
    max_context_tokens: int | None = None
    metrics_file: str | None = DEFAULT_METRICS_FILENAME

    @property
    def models_url(self) -> str:
        return f"{self.base_url}/v1/models"

    @property
    def messages_url(self) -> str:
        return f"{self.base_url}/v1/messages"

    def resolved_worker_settings_path(self) -> Path:
        if self.worker_settings_path:
            return Path(self.worker_settings_path).expanduser()
        packaged = default_worker_settings_path()
        if packaged.is_file():
            return packaged
        repo_template = Path(__file__).resolve().parents[2] / "templates" / "worker-settings.json"
        return repo_template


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
    max_context_tokens = _parse_positive_int(
        env.get("DELEGATE_MAX_CONTEXT_TOKENS"),
        name="DELEGATE_MAX_CONTEXT_TOKENS",
        default=None,
    )
    health_timeout = _parse_positive_float(
        env.get("DELEGATE_HEALTH_TIMEOUT_SECONDS"),
        name="DELEGATE_HEALTH_TIMEOUT_SECONDS",
        default=DEFAULT_HEALTH_TIMEOUT_SECONDS,
    )
    health_probe_timeout = _parse_positive_float(
        env.get("DELEGATE_HEALTH_PROBE_TIMEOUT_SECONDS"),
        name="DELEGATE_HEALTH_PROBE_TIMEOUT_SECONDS",
        default=DEFAULT_HEALTH_PROBE_TIMEOUT_SECONDS,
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
    permission_mode = _normalize_permission_mode(env.get("DELEGATE_PERMISSION_MODE"))
    permission_prompts = _normalize_permission_prompts(env.get("DELEGATE_PERMISSION_PROMPTS"))
    claude_config_dir = (env.get("DELEGATE_CLAUDE_CONFIG_DIR") or "").strip() or None
    worker_settings_path = (env.get("DELEGATE_WORKER_SETTINGS") or "").strip() or None
    metrics_file = _normalize_metrics_file(env.get("DELEGATE_METRICS_FILE"))
    return DelegateConfig(
        base_url=base_url,
        model=model,
        auth_token=auth_token,
        allowed_tools=allowed_tools,
        timeout_seconds=timeout,
        max_turns=max_turns,
        claude_bin=claude_bin,
        health_timeout_seconds=health_timeout,
        health_probe_timeout_seconds=health_probe_timeout,
        permission_mode=permission_mode,
        permission_prompts=permission_prompts,
        claude_config_dir=claude_config_dir,
        worker_settings_path=worker_settings_path,
        max_context_tokens=max_context_tokens,
        metrics_file=metrics_file,
    )
