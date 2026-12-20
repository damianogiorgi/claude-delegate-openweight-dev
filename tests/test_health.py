"""delegate_health success and connection-failure tests."""

from __future__ import annotations

import json
import urllib.error

import pytest

from claude_delegate_openweight.config import DelegateConfig
from claude_delegate_openweight.health import DelegateHealthError, check_health
from claude_delegate_openweight.server import delegate_health


def test_health_success_reports_latency_and_model(config: DelegateConfig) -> None:
    payload = {"object": "list", "data": [{"id": "qwen4"}, {"id": "other"}]}

    def fetch(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        assert url == "http://127.0.0.1:8000/v1/models"
        assert headers["Authorization"] == "Bearer dummy"
        assert timeout == 5.0
        return 200, json.dumps(payload).encode("utf-8")

    report = check_health(config, fetch=fetch)
    assert report["ok"] is True
    assert report["reachable"] is True
    assert report["model_listed"] is True
    assert report["model"] == "qwen4"
    assert report["models"] == ["qwen4", "other"]
    assert report["http_status"] == 200
    assert report["latency_ms"] >= 0
    assert report["fallback"] is False


def test_health_reports_missing_model(config: DelegateConfig) -> None:
    def fetch(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        return 200, json.dumps({"data": [{"id": "something-else"}]}).encode("utf-8")

    report = check_health(config, fetch=fetch)
    assert report["ok"] is False
    assert report["reachable"] is True
    assert report["model_listed"] is False
    assert "not listed" in report["error"]


def test_health_connection_failure_is_actionable(config: DelegateConfig) -> None:
    def fetch(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        raise urllib.error.URLError("Connection refused")

    with pytest.raises(DelegateHealthError, match="unreachable") as excinfo:
        check_health(config, fetch=fetch)
    message = str(excinfo.value)
    assert "SSH tunnel" in message
    assert "will not fall back to Anthropic" in message
    assert "EC2" in message


def test_health_timeout_fails_fast(config: DelegateConfig) -> None:
    def fetch(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        raise TimeoutError("timed out")

    with pytest.raises(DelegateHealthError, match="timed out"):
        check_health(config, fetch=fetch)


def test_delegate_health_tool_raises_on_connection_failure(
    monkeypatch: pytest.MonkeyPatch, config: DelegateConfig
) -> None:
    monkeypatch.setattr("claude_delegate_openweight.server.load_config", lambda: config)

    def boom(_config: DelegateConfig) -> dict:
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
        lambda _config: {
            "ok": True,
            "reachable": True,
            "model_listed": True,
            "fallback": False,
        },
    )
    payload = json.loads(delegate_health())
    assert payload["ok"] is True
    assert payload["fallback"] is False
