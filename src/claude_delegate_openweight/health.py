"""Three-level preflight check for the open-weight Anthropic-compatible backend."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from claude_delegate_openweight.config import MIN_RECOMMENDED_CONTEXT_TOKENS, DelegateConfig

# method, url, headers, timeout, optional JSON body
RequestFn = Callable[..., tuple[int, bytes]]

PONG_PROMPT = "Reply with exactly the word PONG and nothing else."
WEATHER_TOOL = {
    "name": "get_weather",
    "description": "Get the current weather in a given location",
    "input_schema": {
        "type": "object",
        "properties": {
            "location": {
                "type": "string",
                "description": "The city and state, e.g. San Francisco, CA",
            }
        },
        "required": ["location"],
    },
}


class DelegateHealthError(RuntimeError):
    """Raised when the backend cannot be reached. Fail fast; never fall back."""


def _default_request(
    method: str,
    url: str,
    headers: dict[str, str],
    timeout: float,
    body: bytes | None = None,
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        # HTTP errors still prove the server is reachable.
        payload = exc.read() if exc.fp is not None else b""
        return int(exc.code), payload


def _actionable_unreachable_message(config: DelegateConfig, reason: str) -> str:
    return (
        f"Open-weight backend unreachable at {config.models_url}: {reason}. "
        "The delegate will not fall back to Anthropic. "
        "Check that the model server is running, then restore connectivity: "
        "open the SSH tunnel (`ssh -N -L 8000:127.0.0.1:8000 ubuntu@<ec2-host>`), "
        "confirm Tailscale can reach the host, or start the EC2 instance if it is stopped."
    )


def _auth_headers(config: DelegateConfig, *, json_body: bool = False) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {config.auth_token}",
        "x-api-key": config.auth_token,
        "anthropic-version": "2023-06-01",
    }
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _extract_model_cards(payload: Any) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("id"):
                    cards.append(item)
                elif isinstance(item, str):
                    cards.append({"id": item})
        models = payload.get("models")
        if isinstance(models, list):
            for item in models:
                if isinstance(item, dict):
                    model_id = item.get("id") or item.get("name") or item.get("model")
                    if model_id:
                        card = dict(item)
                        card["id"] = str(model_id)
                        cards.append(card)
                elif isinstance(item, str):
                    cards.append({"id": item})
    elif isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict) and item.get("id"):
                cards.append(item)
            elif isinstance(item, str):
                cards.append({"id": item})
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for card in cards:
        model_id = str(card.get("id"))
        if model_id not in seen:
            seen.add(model_id)
            unique.append(card)
    return unique


def _model_ids(cards: list[dict[str, Any]]) -> list[str]:
    return [str(card["id"]) for card in cards if card.get("id")]


def _max_model_len(card: dict[str, Any] | None) -> int | None:
    if not card:
        return None
    raw = card.get("max_model_len")
    if raw is None:
        raw = card.get("max_model_length") or card.get("context_length")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _decode_json(body: bytes) -> tuple[Any | None, str | None]:
    if not body:
        return None, "empty response body"
    try:
        return json.loads(body.decode("utf-8")), None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, str(exc)


def _content_blocks(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    content = payload.get("content")
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []


def _response_text(payload: Any) -> str:
    parts: list[str] = []
    for block in _content_blocks(payload):
        if block.get("type") == "text" and block.get("text"):
            parts.append(str(block["text"]))
    if parts:
        return "\n".join(parts)
    if isinstance(payload, dict):
        for key in ("result", "output_text", "completion"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return ""


def _has_tool_use(payload: Any, tool_name: str) -> bool:
    for block in _content_blocks(payload):
        if block.get("type") == "tool_use" and str(block.get("name") or "") == tool_name:
            return True
    return False


def _call_request(
    request_fn: RequestFn,
    method: str,
    url: str,
    headers: dict[str, str],
    timeout: float,
    body: bytes | None = None,
) -> tuple[int, bytes]:
    try:
        return request_fn(method, url, headers, timeout, body)
    except TypeError:
        # Older test doubles used the GET-only (url, headers, timeout) shape.
        if method != "GET":
            raise
        return request_fn(url, headers, timeout)  # type: ignore[misc, call-arg]


def _level_result(
    *,
    name: str,
    status: str,
    latency_ms: float | None = None,
    **extra: Any,
) -> dict[str, Any]:
    result = {"name": name, "status": status, "ok": status != "fail"}
    if latency_ms is not None:
        result["latency_ms"] = latency_ms
    result.update(extra)
    return result


def check_health(
    config: DelegateConfig,
    *,
    fetch: RequestFn | None = None,
    request: RequestFn | None = None,
    quick: bool = False,
) -> dict[str, Any]:
    """Run the three-level backend preflight.

    Level 1 always runs ``GET /v1/models``. When ``quick`` is false (the
    default), level 2 sends a simple ``PONG`` messages round-trip and level 3
    sends a dummy ``get_weather`` tool-use round-trip.

    Raises ``DelegateHealthError`` when the backend cannot be reached so the
    orchestrator fails fast instead of silently editing files or using Anthropic.
    """

    request_fn = request or fetch or _default_request
    headers = _auth_headers(config)
    started = time.perf_counter()
    try:
        status, body = _call_request(
            request_fn,
            "GET",
            config.models_url,
            headers,
            config.health_timeout_seconds,
        )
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
    payload, parse_error = _decode_json(body) if body else (None, None)
    cards = _extract_model_cards(payload) if payload is not None else []
    models = _model_ids(cards)
    model_listed = config.model in models
    matched = next((card for card in cards if str(card.get("id")) == config.model), None)
    max_model_len = _max_model_len(matched)
    reachable = 200 <= status < 500
    warnings: list[str] = []
    errors: list[str] = []

    level1_status = "pass"
    if parse_error:
        level1_status = "fail"
        errors.append(f"backend responded but /v1/models was not valid JSON: {parse_error}")
    elif not reachable or status >= 400:
        level1_status = "fail"
        errors.append(
            f"Backend returned HTTP {status} from {config.models_url}. "
            "Check DELEGATE_AUTH_TOKEN and the server logs."
        )
    elif not model_listed:
        level1_status = "fail"
        errors.append(
            f"Backend is reachable but DELEGATE_MODEL={config.model!r} is not listed by "
            f"{config.models_url}. Served models: {models or ['(none)']}. "
            "Start vLLM with --served-model-name matching DELEGATE_MODEL."
        )
    elif max_model_len is not None and max_model_len < MIN_RECOMMENDED_CONTEXT_TOKENS:
        level1_status = "warn"
        warnings.append(
            f"max_model_len={max_model_len} is below {MIN_RECOMMENDED_CONTEXT_TOKENS}. "
            "Claude Code worker sessions often need a larger context window; "
            "raise vLLM --max-model-len if the served model supports it."
        )

    levels: dict[str, Any] = {
        "models": _level_result(
            name="models",
            status=level1_status,
            latency_ms=latency_ms,
            http_status=status,
            model_listed=model_listed,
            max_model_len=max_model_len,
        )
    }

    if not quick and level1_status != "fail":
        levels["messages"] = _probe_messages(config, request_fn)
        levels["tool_use"] = _probe_tool_use(config, request_fn)
        for level in (levels["messages"], levels["tool_use"]):
            if level["status"] == "fail":
                errors.append(str(level.get("error") or f"{level['name']} probe failed"))
            elif level["status"] == "warn" and level.get("warning"):
                warnings.append(str(level["warning"]))
    elif quick:
        levels["messages"] = _level_result(name="messages", status="skip", skipped=True)
        levels["tool_use"] = _level_result(name="tool_use", status="skip", skipped=True)

    if errors:
        overall = "fail"
    elif warnings:
        overall = "warn"
    else:
        overall = "pass"

    result: dict[str, Any] = {
        "ok": overall != "fail",
        "status": overall,
        "quick": quick,
        "reachable": reachable,
        "base_url": config.base_url,
        "models_url": config.models_url,
        "messages_url": config.messages_url,
        "http_status": status,
        "latency_ms": latency_ms,
        "model": config.model,
        "model_listed": model_listed,
        "models": models,
        "max_model_len": max_model_len,
        "fallback": False,
        "warnings": warnings,
        "levels": levels,
    }
    if errors:
        result["error"] = errors[0]
        result["errors"] = errors
    elif parse_error:
        result["error"] = parse_error
    return result


def _post_messages(
    config: DelegateConfig,
    request_fn: RequestFn,
    payload: dict[str, Any],
) -> tuple[int, Any | None, str | None, float]:
    body = json.dumps(payload).encode("utf-8")
    headers = _auth_headers(config, json_body=True)
    started = time.perf_counter()
    try:
        status, raw = _call_request(
            request_fn,
            "POST",
            config.messages_url,
            headers,
            config.health_probe_timeout_seconds,
            body,
        )
    except TimeoutError:
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return 0, None, f"timed out after {config.health_probe_timeout_seconds:.1f}s", latency_ms
    except (urllib.error.URLError, OSError) as exc:
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return 0, None, str(getattr(exc, "reason", exc)), latency_ms
    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    decoded, parse_error = _decode_json(raw)
    return status, decoded, parse_error, latency_ms


def _probe_messages(config: DelegateConfig, request_fn: RequestFn) -> dict[str, Any]:
    status, payload, error, latency_ms = _post_messages(
        config,
        request_fn,
        {
            "model": config.model,
            "max_tokens": 32,
            "messages": [{"role": "user", "content": PONG_PROMPT}],
        },
    )
    if error and payload is None:
        return _level_result(
            name="messages",
            status="fail",
            latency_ms=latency_ms,
            http_status=status or None,
            error=f"POST {config.messages_url} text probe failed: {error}",
        )
    if status >= 400 or status == 0:
        return _level_result(
            name="messages",
            status="fail",
            latency_ms=latency_ms,
            http_status=status,
            error=(
                f"POST {config.messages_url} returned HTTP {status}. "
                "Confirm the server exposes an Anthropic-compatible /v1/messages endpoint."
            ),
        )
    text = _response_text(payload)
    if "PONG" not in text.upper():
        return _level_result(
            name="messages",
            status="fail",
            latency_ms=latency_ms,
            http_status=status,
            response_text=text[:240],
            error=(
                "Text round-trip did not contain PONG. "
                f"Model replied: {text[:240] or '(empty)'}."
            ),
        )
    return _level_result(
        name="messages",
        status="pass",
        latency_ms=latency_ms,
        http_status=status,
        pong=True,
    )


def _probe_tool_use(config: DelegateConfig, request_fn: RequestFn) -> dict[str, Any]:
    status, payload, error, latency_ms = _post_messages(
        config,
        request_fn,
        {
            "model": config.model,
            "max_tokens": 256,
            "tools": [WEATHER_TOOL],
            "tool_choice": {"type": "any"},
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Call the get_weather tool for San Francisco, CA. "
                        "Do not answer in plain text."
                    ),
                }
            ],
        },
    )
    if error and payload is None:
        return _level_result(
            name="tool_use",
            status="fail",
            latency_ms=latency_ms,
            http_status=status or None,
            error=f"POST {config.messages_url} tool-use probe failed: {error}",
        )
    if status >= 400 or status == 0:
        return _level_result(
            name="tool_use",
            status="fail",
            latency_ms=latency_ms,
            http_status=status,
            error=(
                f"POST {config.messages_url} tool-use probe returned HTTP {status}. "
                "vLLM needs --enable-auto-tool-choice and --tool-call-parser "
                "so Claude Code can emit tool_use blocks."
            ),
        )
    if not _has_tool_use(payload, "get_weather"):
        text = _response_text(payload)
        return _level_result(
            name="tool_use",
            status="fail",
            latency_ms=latency_ms,
            http_status=status,
            response_text=text[:240],
            error=(
                "Tool-use probe did not return a get_weather tool_use block. "
                "Start vLLM with --enable-auto-tool-choice and a matching "
                "--tool-call-parser (qwen4 in the reference guide). "
                f"Model replied: {text[:240] or '(no text)'}."
            ),
        )
    return _level_result(
        name="tool_use",
        status="pass",
        latency_ms=latency_ms,
        http_status=status,
        tool_use=True,
        tool_name="get_weather",
    )
