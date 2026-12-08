"""MCP Streamable HTTP 최소 서버. JSON-RPC 2.0 요청 하나당 응답 하나."""

import json
import uuid
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from mcp_catalog import catalog

PROTOCOL_VERSION = "2025-11-25"

TOOLS = [
    {
        "name": "catalog_search",
        "description": "서비스 카탈로그를 키워드로 검색한다.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 3},
            },
            "required": ["query"],
        },
    },
    {
        "name": "service_status",
        "description": "서비스의 현재 상태를 조회한다.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"service": {"type": "string", "minLength": 1, "maxLength": 64}},
            "required": ["service"],
        },
    },
]

app = FastAPI(title="AIOps MCP Catalog", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP"}


@app.post("/mcp")
async def mcp(request: Request) -> Response:
    body: dict[str, Any] = await request.json()
    method = body.get("method")
    request_id = body.get("id")
    if isinstance(method, str) and method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "initialize":
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "aiops-mcp-catalog", "version": "0.1.0"},
                },
            },
            headers={"Mcp-Session-Id": str(uuid.uuid4())},
        )
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        params = body.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            structured = _call_tool(name, arguments)
        except (KeyError, TypeError, ValueError) as error:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32602, "message": f"invalid params: {error}"},
                },
                status_code=200,
            )
        return _result(
            request_id,
            {
                "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
                "structuredContent": structured,
                "isError": False,
            },
        )
    return JSONResponse(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        },
        status_code=200,
    )


def _result(request_id: object, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})


def _call_tool(name: object, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "catalog_search":
        query = arguments["query"]
        limit = int(arguments.get("limit", 3))
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must not be empty")
        items = catalog.search(query, limit)
        return {"items": items, "total": len(items)}
    if name == "service_status":
        service = arguments["service"]
        if not isinstance(service, str) or not service.strip():
            raise ValueError("service must not be empty")
        return catalog.status(service)
    raise KeyError(f"unknown tool: {name}")
