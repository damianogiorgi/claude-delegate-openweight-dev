"""delegate_health success, warnings, probes, and connection-failure tests."""

from __future__ import annotations

import json
import urllib.error
from typing import Any

import pytest

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.health import DelegateHealthError, check_health
from claude_delegate_openweight.server import delegate_health


def _models_payload(*, max_model_len: int | None = 131072) -> dict[str, Any]:
    card: dict[str, Any] = {"id": "qwen4"}
    if max_model_len is not None:
        card["max_model_len"] = max_model_len
    return {"object": "list", "data": [card, {"id": "other"}]}


def _request_router(
    *,
    models: dict[str, Any] | None = None,
    pong: str = "PONG",
    tool_use: bool = True,
    models_status: int = 200,
) -> Any:
    models = models if models is not None else _models_payload()

    def request(
        method: str,
        url: str,
        headers: dict[str, str],
        timeout: float,
        body: bytes | None = None,
    ) -> tuple[int, bytes]:
        assert headers["Authorization"] == "Bearer dummy"
        if method == "GET":
            assert url == "http://127.0.0.1:8000/v1/models"
            assert timeout == 5.0
            return models_status, json.dumps(models).encode("utf-8")
        assert method == "POST"
        assert url == "http://127.0.0.1:8000/v1/messages"
        payload = json.loads((body or b"{}").decode("utf-8"))
        if payload.get("tools"):
            if tool_use:
                content = [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "get_weather",
                        "input": {"location": "San Francisco, CA"},
                    }
                ]
            else:
                content = [{"type": "text", "text": "It is sunny."}]
            return 200, json.dumps({"content": content, "stop_reason": "tool_use"}).encode(
                "utf-8"
            )
        return 200, json.dumps(
            {"content": [{"type": "text", "text": pong}], "stop_reason": "end_turn"}
        ).encode("utf-8")

    return request


def test_health_success_reports_latency_and_model(config: DelegateConfig) -> None:
    report = check_health(config, request=_request_router(), quick=True)
    assert report["ok"] is True
    assert report["status"] == "pass"
    assert report["reachable"] is True
    assert report["model_listed"] is True
    assert report["model"] == "qwen4"
    assert report["models"] == ["qwen4", "other"]
    assert report["http_status"] == 200
    assert report["latency_ms"] >= 0
    assert report["fallback"] is False
    assert report["max_model_len"] == 131072
    assert report["levels"]["messages"]["status"] == "skip"
    assert report["quick"] is True


def test_full_health_runs_pong_and_tool_use_probes(config: DelegateConfig) -> None:
    report = check_health(config, request=_request_router())
    assert report["ok"] is True
    assert report["status"] == "pass"
    assert report["levels"]["models"]["status"] == "pass"
    assert report["levels"]["messages"]["status"] == "pass"
    assert report["levels"]["messages"]["pong"] is True
    assert report["levels"]["tool_use"]["status"] == "pass"
    assert report["levels"]["tool_use"]["tool_use"] is True


def test_health_warns_when_context_is_small(config: DelegateConfig) -> None:
    report = check_health(
        config,
        request=_request_router(models=_models_payload(max_model_len=32768)),
        quick=True,
    )
    assert report["ok"] is True
    assert report["status"] == "warn"
    assert report["max_model_len"] == 32768
    assert any("65536" in warning for warning in report["warnings"])


def test_health_fails_when_tool_use_missing(config: DelegateConfig) -> None:
    report = check_health(config, request=_request_router(tool_use=False))
    assert report["ok"] is False
    assert report["status"] == "fail"
    assert report["levels"]["tool_use"]["status"] == "fail"
    assert "tool_use" in report["error"]
    assert "--enable-auto-tool-choice" in report["error"]


def test_health_fails_when_pong_missing(config: DelegateConfig) -> None:
    report = check_health(config, request=_request_router(pong="hello"))
    assert report["ok"] is False
    assert report["levels"]["messages"]["status"] == "fail"
    assert "PONG" in report["error"]


def test_health_reports_missing_model(config: DelegateConfig) -> None:
    def request(
        method: str,
        url: str,
        headers: dict[str, str],
        timeout: float,
        body: bytes | None = None,
    ) -> tuple[int, bytes]:
        return 200, json.dumps({"data": [{"id": "something-else"}]}).encode("utf-8")

    report = check_health(config, request=request, quick=True)
    assert report["ok"] is False
    assert report["reachable"] is True
    assert report["model_listed"] is False
    assert "not listed" in report["error"]


def test_health_connection_failure_is_actionable(config: DelegateConfig) -> None:
    def request(
        method: str,
        url: str,
        headers: dict[str, str],
        timeout: float,
        body: bytes | None = None,
    ) -> tuple[int, bytes]:
        raise urllib.error.URLError("Connection refused")

    with pytest.raises(DelegateHealthError, match="unreachable") as excinfo:
        check_health(config, request=request)
    message = str(excinfo.value)
    assert "SSH tunnel" in message
    assert "will not fall back to Anthropic" in message
    assert "EC2" in message


def test_health_timeout_fails_fast(config: DelegateConfig) -> None:
    def request(
        method: str,
        url: str,
        headers: dict[str, str],
        timeout: float,
        body: bytes | None = None,
    ) -> tuple[int, bytes]:
        raise TimeoutError("timed out")

    with pytest.raises(DelegateHealthError, match="timed out"):
        check_health(config, request=request)


def test_delegate_health_tool_raises_on_connection_failure(
    monkeypatch: pytest.MonkeyPatch, config: DelegateConfig
) -> None:
    monkeypatch.setattr("claude_delegate_openweight.server.load_config", lambda: config)

    def boom(_config: DelegateConfig, **_kwargs: object) -> dict:
        raise DelegateHealthError("Open-weight backend unreachable at http://127.0.0.1:8000/v1/models")

    monkeypatch.setattr("claude_delegate_openweight.server.check_health", boom)
    with pytest.raises(RuntimeError, match="unreachable"):
        delegate_health()


def test_delegate_health_tool_success(
    monkeypatch: pytest.MonkeyPatch, config: DelegateConfig
) -> None:
    monkeypatch.setattr("claude_delegate_openweight.server.load_config", lambda: config)
    monkeypatch.setattr(
        "claude_delegate_openweight.server.check_health",
        lambda _config, quick=False: {
            "ok": True,
            "status": "pass",
            "reachable": True,
            "model_listed": True,
            "fallback": False,
            "quick": quick,
        },
    )
    payload = json.loads(delegate_health())
    assert payload["ok"] is True
    assert payload["fallback"] is False
    quick_payload = json.loads(delegate_health(quick=True))
    assert quick_payload["quick"] is True
