package aiops.target.toolruntime.mcp.api;

import aiops.target.toolruntime.mcp.application.McpPromptService;
import aiops.target.toolruntime.mcp.application.McpProtocolException;
import aiops.target.toolruntime.mcp.application.McpResourceService;
import aiops.target.toolruntime.mcp.application.McpSubscriptionService;
import aiops.target.toolruntime.mcp.application.McpToolService;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 * MCP Streamable HTTP 엔드포인트. JSON-RPC 2.0 메시지 하나를 받아 JSON으로 응답한다.
 *
 * <p>지원 메서드: {@code initialize}, {@code notifications/initialized}, {@code ping}, {@code tools/list},
 * {@code tools/call}, {@code prompts/list}, {@code prompts/get}, {@code resources/list}, {@code resources/read},
 * {@code resources/subscribe}, {@code resources/unsubscribe}.
 * 알림은 202로 응답하고 본문을 보내지 않는다.
 */
@RestController
public class McpController {

    static final String PROTOCOL_VERSION = "2026-07-28";
    static final List<String> SUPPORTED_PROTOCOL_VERSIONS =
            List.of("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05");
    static final String SERVER_NAME = "aiops-tool-runtime";
    static final String SERVER_VERSION = "1.0.0";

    private final McpToolService service;
    private final McpPromptService prompts;
    private final McpResourceService resources;
    private final McpSubscriptionService subscriptions;

    public McpController(
            McpToolService service,
            McpPromptService prompts,
            McpResourceService resources,
            McpSubscriptionService subscriptions) {
        this.service = service;
        this.prompts = prompts;
        this.resources = resources;
        this.subscriptions = subscriptions;
    }

    @PostMapping(
            path = "/mcp",
            consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<Map<String, Object>> handle(@RequestBody McpRequest request) {
        if (request.method() == null) {
            return ResponseEntity.ok(error(request.id(), -32600, "method is required"));
        }
        if (request.method().startsWith("notifications/")) {
            return ResponseEntity.accepted().build();
        }
        if (!"2.0".equals(request.jsonrpc())) {
            return ResponseEntity.ok(error(request.id(), -32600, "jsonrpc must be 2.0"));
        }
        try {
            return ResponseEntity.ok(success(request.id(), dispatch(request)));
        } catch (McpProtocolException e) {
            return ResponseEntity.ok(error(request.id(), e.code(), e.getMessage()));
        }
    }

    private Object dispatch(McpRequest request) {
        return switch (request.method()) {
            case "initialize" -> initialize(request.params());
            case "ping" -> Map.of();
            case "tools/list" -> Map.of("tools", service.listTools());
            case "tools/call" -> call(request.params());
            case "prompts/list" -> Map.of("prompts", prompts.list());
            case "prompts/get" -> prompts.get(request.params());
            case "resources/list" -> Map.of("resources", resources.list());
            case "resources/read" -> resources.read(request.params());
            case "resources/subscribe" -> subscribe(request.params());
            case "resources/unsubscribe" -> unsubscribe(request.params());
            default -> throw new McpProtocolException(-32601, "method not found: " + request.method());
        };
    }

    private static Map<String, Object> initialize(Map<String, Object> params) {
        Object requested = params == null ? null : params.get("protocolVersion");
        String negotiated = requested instanceof String version && SUPPORTED_PROTOCOL_VERSIONS.contains(version)
                ? version
                : PROTOCOL_VERSION;
        Map<String, Object> capabilities = Map.of("tools", Map.of("listChanged", false));
        Map<String, Object> serverInfo = Map.of("name", SERVER_NAME, "version", SERVER_VERSION);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("protocolVersion", negotiated);
        result.put("capabilities", capabilities);
        result.put("serverInfo", serverInfo);
        return result;
    }

    private Object subscribe(Map<String, Object> params) {
        String uri = resourceUri(params);
        if (!resources.exists(uri)) {
            throw new McpProtocolException(-32602, "resource not found: " + uri);
        }
        subscriptions.subscribe(uri);
        return Map.of();
    }

    private Object unsubscribe(Map<String, Object> params) {
        subscriptions.unsubscribe(resourceUri(params));
        return Map.of();
    }

    private static String resourceUri(Map<String, Object> params) {
        if (params == null || !(params.get("uri") instanceof String uri)) {
            throw new McpProtocolException(-32602, "resources params.uri is required");
        }
        return uri;
    }

    private Object call(Map<String, Object> params) {
        if (params == null) {
            throw new McpProtocolException(-32602, "tools/call.params is required");
        }
        Object name = params.get("name");
        Object arguments = params.get("arguments");
        if (!(name instanceof String toolName)) {
            throw new McpProtocolException(-32602, "tools/call.params.name must be a string");
        }
        if (arguments != null && !(arguments instanceof Map<?, ?>)) {
            throw new McpProtocolException(-32602, "tools/call.params.arguments must be an object");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> toolArguments = arguments == null ? Map.of() : (Map<String, Object>) arguments;
        return service.callTool(toolName, toolArguments);
    }

    private static Map<String, Object> success(Object id, Object result) {
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("jsonrpc", "2.0");
        response.put("id", id);
        response.put("result", result);
        return response;
    }

    private static Map<String, Object> error(Object id, int code, String message) {
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("jsonrpc", "2.0");
        response.put("id", id);
        response.put("error", Map.of("code", code, "message", message));
        return response;
    }
}
