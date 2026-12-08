"""MCP Streamable HTTP 최소 서버. JSON-RPC 2.0 요청 하나당 응답 하나."""

import asyncio
import json
import os
import uuid
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.responses import Response as PlainResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

from mcp_catalog import catalog
from mcp_catalog.health import StatusProbe
from mcp_catalog.security import RateLimiter, SecuritySettings, check_request

PROTOCOL_VERSION = "2025-11-25"
REQUEST_COUNT = Counter("mcp_catalog_requests_total", "MCP 요청 결과", ["result"])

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
    {
        "name": "service_list",
        "description": "카탈로그의 모든 서비스 상태를 조회한다.",
        "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
    },
    {
        "name": "service_history",
        "description": "서비스 상태 표본과 가동률을 조회한다.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "service": {"type": "string", "minLength": 1, "maxLength": 64},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10},
            },
            "required": ["service"],
        },
    },
]

app = FastAPI(title="AIOps MCP Catalog", version="0.1.0")
app.state.probe = StatusProbe.from_env()
app.state.security = SecuritySettings(
    token=os.getenv("CATALOG_API_TOKEN", "").strip(),
    requests_per_minute=int(os.getenv("CATALOG_RATE_LIMIT_PER_MINUTE", "120")),
)
app.state.rate_limiter = RateLimiter(app.state.security.requests_per_minute)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP"}


@app.get("/metrics")
def metrics() -> PlainResponse:
    return PlainResponse(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/v1/services")
async def list_services(request: Request) -> Response:
    rejected = check_request(request, app.state.security, app.state.rate_limiter)
    if rejected is not None:
        return rejected
    names = [entry.service for entry in catalog.ENTRIES]
    states = await asyncio.gather(*(app.state.probe.status(service) for service in names))
    return JSONResponse({"items": list(states)})


@app.get("/v1/services/{service}")
async def get_service(service: str, request: Request) -> Response:
    rejected = check_request(request, app.state.security, app.state.rate_limiter)
    if rejected is not None:
        return rejected
    if not any(entry.service == service for entry in catalog.ENTRIES):
        return JSONResponse({"error": "service not found"}, status_code=404)
    return JSONResponse(await app.state.probe.status(service))


@app.get("/v1/services/{service}/history")
async def get_service_history(service: str, request: Request, limit: int = 10) -> Response:
    rejected = check_request(request, app.state.security, app.state.rate_limiter)
    if rejected is not None:
        return rejected
    if not any(entry.service == service for entry in catalog.ENTRIES):
        return JSONResponse({"error": "service not found"}, status_code=404)
    return JSONResponse(await app.state.probe.history(service, max(1, min(limit, 20))))


@app.post("/mcp")
async def mcp(request: Request) -> Response:
    rejected = check_request(request, app.state.security, app.state.rate_limiter)
    if rejected is not None:
        REQUEST_COUNT.labels(str(rejected.status_code)).inc()
        return rejected
    REQUEST_COUNT.labels("ok").inc()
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
                    "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                    "serverInfo": {"name": "aiops-mcp-catalog", "version": "0.1.0"},
                },
            },
            headers={"Mcp-Session-Id": str(uuid.uuid4())},
        )
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "resources/list":
        return _result(request_id, {"resources": _resources()})
    if method == "resources/read":
        params = body.get("params") or {}
        try:
            return _result(request_id, await _read_resource(params.get("uri")))
        except (KeyError, TypeError, ValueError) as error:
            return _rpc_error(request_id, -32602, f"invalid params: {error}")
    if method == "prompts/list":
        return _result(request_id, {"prompts": _prompts()})
    if method == "prompts/get":
        params = body.get("params") or {}
        try:
            return _result(request_id, await _get_prompt(params.get("name"), params.get("arguments") or {}))
        except (KeyError, TypeError, ValueError) as error:
            return _rpc_error(request_id, -32602, f"invalid params: {error}")
    if method == "tools/call":
        params = body.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            structured = await _call_tool(name, arguments)
        except (KeyError, TypeError, ValueError) as error:
            return _rpc_error(request_id, -32602, f"invalid params: {error}")
        return _result(
            request_id,
            {
                "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
                "structuredContent": structured,
                "isError": False,
            },
        )
    return _rpc_error(request_id, -32601, f"method not found: {method}")


def _rpc_error(request_id: object, code: int, message: str) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}},
        status_code=200,
    )


def _resources() -> list[dict[str, object]]:
    return [
        {
            "uri": f"catalog://services/{entry.service}",
            "name": entry.service,
            "description": entry.summary,
            "mimeType": "application/json",
        }
        for entry in catalog.ENTRIES
    ] + [
        {
            "uri": f"catalog://services/{entry.service}/history",
            "name": f"{entry.service}-history",
            "description": "상태 이력",
            "mimeType": "application/json",
        }
        for entry in catalog.ENTRIES
    ]


def _prompts() -> list[dict[str, object]]:
    return [
        {
            "name": "service-overview",
            "description": "서비스 상태와 설명을 요약한다.",
            "arguments": [{"name": "service", "description": "서비스 이름", "required": True}],
        }
    ]


async def _read_resource(uri: object) -> dict[str, object]:
    if not isinstance(uri, str) or not uri.startswith("catalog://services/"):
        raise ValueError("unsupported resource uri")
    path = uri.removeprefix("catalog://services/")
    history = path.endswith("/history")
    service = path.removesuffix("/history")
    entry = next((item for item in catalog.ENTRIES if item.service == service), None)
    if entry is None:
        raise KeyError(f"unknown service: {service}")
    if history:
        state = await app.state.probe.history(service, 10)
        body = {"service": entry.service, "history": state}
    else:
        state = await app.state.probe.status(service)
        body = {
            "service": entry.service,
            "summary": entry.summary,
            "tags": list(entry.tags),
            "status": state["status"],
        }
    return {
        "contents": [
            {"uri": uri, "mimeType": "application/json", "text": json.dumps(body, ensure_ascii=False)}
        ]
    }


async def _get_prompt(name: object, arguments: dict[str, object]) -> dict[str, object]:
    if name != "service-overview":
        raise KeyError(f"unknown prompt: {name}")
    service = arguments.get("service")
    if not isinstance(service, str) or not service:
        raise ValueError("service argument is required")
    state = await app.state.probe.status(service)
    return {
        "description": "서비스 개요",
        "messages": [
            {
                "role": "user",
                "content": {
                    "type": "text",
                    "text": f"{service} 상태는 {state['status']}입니다. 장애 여부를 요약해 주세요.",
                },
            }
        ],
    }


def _result(request_id: object, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})


async def _call_tool(name: object, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "catalog_search":
        query = arguments["query"]
        limit = int(arguments.get("limit", 3))
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must not be empty")
        items = catalog.search(query, limit)
        statuses = await asyncio.gather(*(app.state.probe.status(item["service"]) for item in items))
        for item, state in zip(items, statuses, strict=True):
            item["status"] = state["status"]
            item["source"] = state.get("source", "live")
        return {"items": items, "total": len(items)}
    if name == "service_history":
        service = arguments["service"]
        if not isinstance(service, str) or not service.strip():
            raise ValueError("service must not be empty")
        limit = int(arguments.get("limit", 10))
        return await app.state.probe.history(service, limit)
    if name == "service_list":
        names = [entry.service for entry in catalog.ENTRIES]
        states = await asyncio.gather(*(app.state.probe.status(service) for service in names))
        return {"items": list(states), "total": len(states)}
    if name == "service_status":
        service = arguments["service"]
        if not isinstance(service, str) or not service.strip():
            raise ValueError("service must not be empty")
        return await app.state.probe.status(service)
    raise KeyError(f"unknown tool: {name}")
