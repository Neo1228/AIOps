from __future__ import annotations

import httpx
import pytest
from conftest import UPSTREAM_BASE_URL, RecordingUpstream, chat
from fastapi.testclient import TestClient

from llm_provider.settings import Settings, parse_model_map


def test_alias_is_mapped_to_upstream_model(client: TestClient, upstream: RecordingUpstream) -> None:
    response = chat(client, model="aiops-chat-large")
    assert response.status_code == 200
    request = upstream.requests[-1]
    assert str(request.url) == f"{UPSTREAM_BASE_URL}/chat/completions"
    assert upstream.last_json()["model"] == "qwen2.5:3b"


def test_response_model_is_restored_to_alias(client: TestClient) -> None:
    body = chat(client).json()
    assert body["model"] == "aiops-chat-small"
    assert body["choices"][0]["message"]["content"] == "hello"
    assert body["usage"] == {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}


def test_upstream_model_is_reported_in_header(client: TestClient) -> None:
    response = chat(client, model="aiops-chat-large")
    assert response.json()["model"] == "aiops-chat-large"
    assert response.headers["X-Upstream-Model"] == "qwen2.5:3b"


def test_upstream_model_header_falls_back_to_mapped_model_when_upstream_omits_model(
    client: TestClient, upstream: RecordingUpstream
) -> None:
    upstream.handler = lambda request: httpx.Response(
        200,
        json={
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        },
    )
    response = chat(client)
    assert response.headers["X-Upstream-Model"] == "qwen2.5:1.5b"
    assert response.json()["model"] == "aiops-chat-small"


def test_upstream_model_header_is_absent_on_error_status(
    client: TestClient, upstream: RecordingUpstream
) -> None:
    upstream.handler = lambda request: httpx.Response(500, json={"error": {"message": "boom"}})
    response = chat(client)
    assert response.status_code == 500
    assert "X-Upstream-Model" not in response.headers


def test_temperature_and_seed_defaults_are_injected(client: TestClient, upstream: RecordingUpstream) -> None:
    chat(client)
    sent = upstream.last_json()
    assert sent["temperature"] == 0.0
    assert sent["seed"] == 42


def test_request_temperature_and_seed_take_precedence(
    client: TestClient, upstream: RecordingUpstream
) -> None:
    chat(client, temperature=0.7, seed=3)
    sent = upstream.last_json()
    assert sent["temperature"] == 0.7
    assert sent["seed"] == 3


def test_tools_and_tool_calls_pass_through(client: TestClient, upstream: RecordingUpstream) -> None:
    tools = [{"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object"}}}]
    tool_call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "get_weather", "arguments": '{"city":"Seoul"}'},
    }

    def tool_call_reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-2",
                "object": "chat.completion",
                "created": 1,
                "model": "qwen2.5:1.5b",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": None, "tool_calls": [tool_call]},
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            },
        )

    upstream.handler = tool_call_reply
    messages = [
        {"role": "user", "content": "weather?"},
        {"role": "assistant", "content": None, "tool_calls": [tool_call]},
        {"role": "tool", "tool_call_id": "call_1", "content": "sunny"},
    ]
    response = client.post(
        "/v1/chat/completions",
        json={"model": "aiops-chat-small", "messages": messages, "tools": tools, "max_tokens": 64},
    )
    sent = upstream.last_json()
    assert sent["tools"] == tools
    assert sent["messages"] == messages  # null content 보존
    assert sent["max_tokens"] == 64
    choice = response.json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["tool_calls"] == [tool_call]


def test_unknown_alias_returns_404_without_upstream_call(
    client: TestClient, upstream: RecordingUpstream
) -> None:
    response = chat(client, model="qwen2.5:3b")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "model_not_found"
    assert upstream.requests == []


def test_upstream_connection_failure_returns_502(client: TestClient, upstream: RecordingUpstream) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    upstream.handler = refuse
    response = chat(client)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_unavailable"


def test_upstream_timeout_returns_504(client: TestClient, upstream: RecordingUpstream) -> None:
    def time_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    upstream.handler = time_out
    response = chat(client)
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "upstream_timeout"


def test_upstream_error_status_is_passed_through(client: TestClient, upstream: RecordingUpstream) -> None:
    upstream.handler = lambda request: httpx.Response(
        404, json={"error": {"message": "model not found, try pulling it first", "type": "api_error"}}
    )
    response = chat(client)
    assert response.status_code == 404
    assert "try pulling" in response.json()["error"]["message"]


def test_upstream_invalid_json_returns_502(client: TestClient, upstream: RecordingUpstream) -> None:
    upstream.handler = lambda request: httpx.Response(200, text="<html>")
    assert chat(client).status_code == 502


@pytest.mark.parametrize(
    "body",
    [
        {"messages": [{"role": "user", "content": "hi"}]},  # model 누락
        {"model": "aiops-chat-small", "messages": []},
        {"model": "aiops-chat-small"},
    ],
)
def test_invalid_request_returns_400(client: TestClient, upstream: RecordingUpstream, body: dict) -> None:
    response = client.post("/v1/chat/completions", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert upstream.requests == []


def test_stream_is_rejected(client: TestClient) -> None:
    assert chat(client, stream=True).status_code == 400


def test_models_lists_aliases(client: TestClient) -> None:
    ids = [m["id"] for m in client.get("/v1/models").json()["data"]]
    assert ids == ["aiops-chat-large", "aiops-chat-small"]


def test_health_is_up_without_upstream(client: TestClient, upstream: RecordingUpstream) -> None:
    assert client.get("/health").json() == {"status": "UP"}
    assert upstream.requests == []


def test_upstream_health_reports_models(client: TestClient) -> None:
    response = client.get("/health/upstream")
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["missing_models"]) == ("UP", [])
    assert body["default_provider"] == "ollama"
    assert body["fallbacks"] == []


def test_upstream_health_reports_missing_model(client: TestClient, upstream: RecordingUpstream) -> None:
    upstream.handler = lambda request: httpx.Response(200, json={"data": [{"id": "qwen2.5:1.5b"}]})
    response = client.get("/health/upstream")
    assert response.status_code == 503
    assert response.json()["missing_models"] == ["qwen2.5:3b"]


def test_upstream_health_is_down_when_unreachable(client: TestClient, upstream: RecordingUpstream) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    upstream.handler = refuse
    response = client.get("/health/upstream")
    assert response.status_code == 503
    assert response.json()["status"] == "DOWN"


def test_settings_from_environment() -> None:
    settings = Settings.from_env(
        {
            "LLM_PROVIDER_MODEL_MAP": " a = m:1 , b=m:2 ",
            "LLM_PROVIDER_UPSTREAM_BASE_URL": "http://host:1/v1",
            "LLM_PROVIDER_UPSTREAM_TIMEOUT_SECONDS": "30",
            "LLM_PROVIDER_DEFAULT_SEED": "9",
        }
    )
    assert settings.model_map == {"a": "m:1", "b": "m:2"}
    assert settings.upstream_base_url == "http://host:1/v1"
    assert settings.upstream_timeout_seconds == 30.0
    assert settings.default_seed == 9


def test_settings_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.model_map == {"aiops-chat-small": "qwen2.5:1.5b", "aiops-chat-large": "qwen2.5:3b"}
    assert settings.upstream_timeout_seconds == 9.0


@pytest.mark.parametrize("raw", ["", "no-separator", "=model", "alias="])
def test_invalid_model_map_is_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_model_map(raw)
