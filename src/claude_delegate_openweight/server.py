"""MCP server exposing delegate_health and delegate_implement.

Built with the official MCP Python SDK. In SDK v2 the high-level server class
is ``MCPServer`` (it was named ``FastMCP`` in SDK v1).
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server import MCPServer

from claude_delegate_openweight.config import load_config
from claude_delegate_openweight.health import DelegateHealthError, check_health
from claude_delegate_openweight.implement import run_delegate_implement

mcp = MCPServer(
    "claude-delegate-openweight",
    instructions=(
        "Health-check the open-weight backend with delegate_health, then send "
        "bounded implementation briefs to delegate_implement. Never fall back "
        "to Anthropic tokens or silent direct edits if the worker fails."
    ),
)


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True)


@mcp.tool()
def delegate_health() -> str:
    """Check that the open-weight backend is reachable and serving DELEGATE_MODEL.

    Calls GET {DELEGATE_BASE_URL}/v1/models and reports reachability, latency,
    HTTP status, and whether DELEGATE_MODEL is listed. Fails fast with an
    actionable error when the backend is unreachable (closed SSH tunnel, stopped
    EC2 instance, or a local server that is not running). Never falls back to
    Anthropic.
    """

    config = load_config()
    try:
        report = check_health(config)
    except DelegateHealthError as exc:
        raise RuntimeError(str(exc)) from exc
    if not report.get("ok"):
        # Reachable but misconfigured (missing model, HTTP 4xx) is still a
        # failed health check so the orchestrator does not start a worker.
        raise RuntimeError(report.get("error") or _dump(report))
    return _dump(report)


@mcp.tool()
def delegate_implement(
    task: str,
    target_files: list[str] | None = None,
    working_dir: str | None = None,
    max_turns: int | None = None,
) -> str:
    """Delegate a bounded implementation task to an isolated open-weight worker.

    Spawns headless ``claude -p`` with ANTHROPIC_API_KEY stripped, nested-session
    guards removed, ANTHROPIC_BASE_URL pointed at DELEGATE_BASE_URL, and every
    Claude model alias pinned to DELEGATE_MODEL. Returns stdout, stderr, exit
    code, elapsed seconds, and git diff --stat. On timeout or non-zero exit the
    worker is not retried against Anthropic.
    """

    config = load_config()
    result = run_delegate_implement(
        task,
        config=config,
        target_files=target_files,
        working_dir=working_dir,
        max_turns=max_turns,
    )
    return _dump(result)


def registered_tool_names() -> list[str]:
    """Synchronous helper used by tests; listing tools is async on MCPServer."""

    import asyncio

    tools = asyncio.run(mcp.list_tools())
    return [tool.name for tool in tools]


def main() -> None:
    """Run the MCP server over stdio (Claude Code default transport)."""

    mcp.run()


if __name__ == "__main__":
    main()
