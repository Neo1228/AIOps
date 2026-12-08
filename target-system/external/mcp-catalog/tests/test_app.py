from fastapi.testclient import TestClient

from mcp_catalog.app import app

client = TestClient(app)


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

    assert [tool["name"] for tool in result["tools"]] == ["catalog_search", "service_status"]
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


def test_service_status_and_unknown_service() -> None:
    known = rpc("tools/call", {"name": "service_status", "arguments": {"service": "tool-runtime"}})
    unknown = rpc("tools/call", {"name": "service_status", "arguments": {"service": "missing"}})

    assert known["result"]["structuredContent"]["status"] == "UP"
    assert unknown["result"]["structuredContent"]["status"] == "UNKNOWN"


def test_unknown_tool_and_method_are_json_rpc_errors() -> None:
    unknown_tool = rpc("tools/call", {"name": "missing", "arguments": {}})
    unknown_method = rpc("missing/method")

    assert unknown_tool["error"]["code"] == -32602
    assert unknown_method["error"]["code"] == -32601


def test_invalid_arguments_are_reported() -> None:
    result = rpc("tools/call", {"name": "catalog_search", "arguments": {"query": ""}})

    assert result["error"]["code"] == -32602
