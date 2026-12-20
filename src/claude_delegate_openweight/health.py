"""Reachability probe for the open-weight Anthropic-compatible backend."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from claude_delegate_openweight.config import DelegateConfig

FetchFn = Callable[[str, dict[str, str], float], tuple[int, bytes]]


class DelegateHealthError(RuntimeError):
    """Raised when the backend cannot be reached. Fail fast; never fall back."""


def _default_fetch(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        # HTTP errors still prove the server is reachable.
        body = exc.read() if exc.fp is not None else b""
        return int(exc.code), body


def _actionable_unreachable_message(config: DelegateConfig, reason: str) -> str:
    return (
        f"Open-weight backend unreachable at {config.models_url}: {reason}. "
        "The delegate will not fall back to Anthropic. "
        "Check that the model server is running, then restore connectivity: "
        "open the SSH tunnel (`ssh -N -L 8000:127.0.0.1:8000 ubuntu@<ec2-host>`), "
        "confirm Tailscale can reach the host, or start the EC2 instance if it is stopped."
    )


def _extract_model_ids(payload: Any) -> list[str]:
    ids: list[str] = []
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("id"):
                    ids.append(str(item["id"]))
                elif isinstance(item, str):
                    ids.append(item)
        models = payload.get("models")
        if isinstance(models, list):
            for item in models:
                if isinstance(item, dict):
                    model_id = item.get("id") or item.get("name") or item.get("model")
                    if model_id:
                        ids.append(str(model_id))
                elif isinstance(item, str):
                    ids.append(item)
    elif isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict) and item.get("id"):
                ids.append(str(item["id"]))
            elif isinstance(item, str):
                ids.append(item)
    # Preserve order while dropping duplicates.
    seen: set[str] = set()
    unique: list[str] = []
    for model_id in ids:
        if model_id not in seen:
            seen.add(model_id)
            unique.append(model_id)
    return unique


def check_health(
    config: DelegateConfig,
    *,
    fetch: FetchFn | None = None,
) -> dict[str, Any]:
    """Call ``GET {base}/v1/models`` and report reachability, latency, and model listing.

    Raises ``DelegateHealthError`` when the backend cannot be reached so the
    orchestrator fails fast instead of silently editing files or using Anthropic.
    """

    fetch_fn = fetch or _default_fetch
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {config.auth_token}",
        "anthropic-version": "2023-06-01",
    }
    started = time.perf_counter()
    try:
        status, body = fetch_fn(config.models_url, headers, config.health_timeout_seconds)
    except TimeoutError as exc:
        raise DelegateHealthError(
            _actionable_unreachable_message(config, f"timed out after {config.health_timeout_seconds:.1f}s")
        ) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise DelegateHealthError(_actionable_unreachable_message(config, str(reason))) from exc
    except OSError as exc:
        raise DelegateHealthError(_actionable_unreachable_message(config, str(exc))) from exc

    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    models: list[str] = []
    parse_error: str | None = None
    if body:
        try:
            payload = json.loads(body.decode("utf-8"))
            models = _extract_model_ids(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            parse_error = f"backend responded but /v1/models was not valid JSON: {exc}"

    model_listed = config.model in models
    reachable = 200 <= status < 500
    ok = reachable and status < 400 and model_listed and parse_error is None
    result: dict[str, Any] = {
        "ok": ok,
        "reachable": reachable,
        "base_url": config.base_url,
        "models_url": config.models_url,
        "http_status": status,
        "latency_ms": latency_ms,
        "model": config.model,
        "model_listed": model_listed,
        "models": models,
        "fallback": False,
    }
    if parse_error:
        result["error"] = parse_error
    elif not model_listed:
        result["error"] = (
            f"Backend is reachable but DELEGATE_MODEL={config.model!r} is not listed by "
            f"{config.models_url}. Served models: {models or ['(none)']}. "
            "Start vLLM with --served-model-name matching DELEGATE_MODEL."
        )
    elif status >= 400:
        result["error"] = (
            f"Backend returned HTTP {status} from {config.models_url}. "
            "Check DELEGATE_AUTH_TOKEN and the server logs."
        )
    return result
