import pytest
from fastapi.testclient import TestClient

from mcp_catalog.app import app

client = TestClient(app)


class FakeProbe:
    targets = {
        "chat-api": "x",
        "agent-orchestrator": "x",
        "tool-runtime": "x",
        "llm-gateway": "x",
        "usage-service": "x",
    }

    async def status(self, service: str) -> dict:
        value = "UP" if service != "missing" else "UNKNOWN"
        return {"service": service, "status": value, "source": "test"}

    async def history(self, service: str, limit: int = 10) -> dict:
        samples = [{"status": "UP", "checked_at": "2026-12-08T00:00:00+00:00"}][:limit]
        return {
            "service": service,
            "samples": samples,
            "samples_total": 1,
            "uptime": 1.0,
            "last_status": "UP",
        }


@pytest.fixture(autouse=True)
def fake_probe():
    original = app.state.probe
    app.state.probe = FakeProbe()
    yield
    app.state.probe = original


def rpc(method: str, params: dict | None = None, request_id: str = "1") -> dict:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}},
    )
    assert response.status_code == 200
    return response.json()


def test_health() -> None:
    assert client.get("/health").json() == {"status": "UP"}


def test_initialize_returns_session_and_capabilities() -> None:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": "1", "method": "initialize", "params": {}},
    )

    assert response.status_code == 200
    assert response.headers["Mcp-Session-Id"]
    result = response.json()["result"]
    assert result["protocolVersion"] == "2025-11-25"
    assert "tools" in result["capabilities"]


def test_notification_is_accepted_without_body() -> None:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )

    assert response.status_code == 202


def test_lists_catalog_tools_with_object_schema() -> None:
    result = rpc("tools/list")["result"]

    assert [tool["name"] for tool in result["tools"]] == [
        "catalog_search",
        "service_status",
        "service_list",
        "service_history",
    ]
    schema = result["tools"][0]["inputSchema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["query"]


def test_catalog_search_returns_ranked_items() -> None:
    result = rpc(
        "tools/call",
        {"name": "catalog_search", "arguments": {"query": "quota", "limit": 2}},
    )["result"]

    assert result["isError"] is False
    assert result["structuredContent"]["total"] >= 1
    assert result["structuredContent"]["items"][0]["service"] == "usage-service"


def test_catalog_search_includes_live_status() -> None:
    result = rpc("tools/call", {"name": "catalog_search", "arguments": {"query": "quota"}})["result"]

    assert result["structuredContent"]["items"][0]["service"] == "usage-service"
    assert result["structuredContent"]["items"][0]["status"] == "UP"
    assert result["structuredContent"]["items"][0]["source"] == "test"


def test_service_history_returns_samples_and_uptime() -> None:
    result = rpc("tools/call", {"name": "service_history", "arguments": {"service": "chat-api"}})["result"]

    assert result["structuredContent"]["uptime"] == 1.0
    assert result["structuredContent"]["samples"][0]["status"] == "UP"


def test_rest_service_endpoints_reuse_probe() -> None:
    listed = client.get("/v1/services")
    status = client.get("/v1/services/chat-api")
    history = client.get("/v1/services/chat-api/history?limit=5")
    missing = client.get("/v1/services/missing")

    assert listed.status_code == 200
    assert listed.json()["items"][0]["status"] == "UP"
    assert status.json()["service"] == "chat-api"
    assert history.json()["uptime"] == 1.0
    assert missing.status_code == 404


def test_rest_unknown_service_and_history_limit() -> None:
    missing = client.get("/v1/services/missing")
    history = client.get("/v1/services/chat-api/history?limit=100")

    assert missing.status_code == 404
    assert history.status_code == 200
    assert len(history.json()["samples"]) <= 20


def test_metrics_exposes_request_counter() -> None:
    rpc("tools/list")
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "mcp_catalog_requests_total" in response.text


def test_service_list_returns_all_statuses() -> None:
    result = rpc("tools/call", {"name": "service_list", "arguments": {}})["result"]

    assert result["structuredContent"]["total"] == 5
    assert {item["status"] for item in result["structuredContent"]["items"]} == {"UP"}


def test_service_status_and_unknown_service() -> None:
    known = rpc("tools/call", {"name": "service_status", "arguments": {"service": "tool-runtime"}})
    unknown = rpc("tools/call", {"name": "service_status", "arguments": {"service": "missing"}})

    assert known["result"]["structuredContent"]["status"] == "UP"
    assert known["result"]["structuredContent"]["source"] == "test"
    assert unknown["result"]["structuredContent"]["status"] == "UNKNOWN"


def test_resources_list_and_read_include_live_status() -> None:
    resources = rpc("resources/list")["result"]["resources"]
    read = rpc("resources/read", {"uri": "catalog://services/chat-api"})["result"]

    assert any(item["uri"] == "catalog://services/chat-api" for item in resources)
    assert read["contents"][0]["mimeType"] == "application/json"
    assert '"status": "UP"' in read["contents"][0]["text"]


def test_prompts_list_and_get() -> None:
    prompts = rpc("prompts/list")["result"]["prompts"]
    prompt = rpc("prompts/get", {"name": "service-overview", "arguments": {"service": "chat-api"}})

    assert prompts[0]["name"] == "service-overview"
    assert prompt["result"]["messages"][0]["content"]["type"] == "text"


def test_unknown_resource_and_prompt_are_invalid_params() -> None:
    resource = rpc("resources/read", {"uri": "catalog://services/missing"})
    prompt = rpc("prompts/get", {"name": "missing", "arguments": {"service": "chat-api"}})
    missing_service = rpc("prompts/get", {"name": "service-overview", "arguments": {}})

    assert resource["error"]["code"] == -32602
    assert prompt["error"]["code"] == -32602
    assert missing_service["error"]["code"] == -32602


def test_unknown_tool_and_method_are_json_rpc_errors() -> None:
    unknown_tool = rpc("tools/call", {"name": "missing", "arguments": {}})
    unknown_method = rpc("missing/method")

    assert unknown_tool["error"]["code"] == -32602
    assert unknown_method["error"]["code"] == -32601


def test_invalid_arguments_are_reported() -> None:
    result = rpc("tools/call", {"name": "catalog_search", "arguments": {"query": ""}})

    assert result["error"]["code"] == -32602
