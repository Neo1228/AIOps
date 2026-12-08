package aiops.target.toolruntime.mcp.api;

import java.util.Map;

/** MCP JSON-RPC 2.0 요청. {@code id}는 숫자·문자열·null. */
public record McpRequest(String jsonrpc, Object id, String method, Map<String, Object> params) {}
