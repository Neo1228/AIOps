package aiops.target.toolruntime.mcp.client;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.ObjectMapper;

/**
 * MCP Streamable HTTP 최소 클라이언트. initialize -> tools/list -> tools/call.
 *
 * <p>JSON 응답과 SSE(`text/event-stream`) 응답을 모두 처리한다. 세션 ID는 initialize 응답 헤더
 * {@code Mcp-Session-Id}가 있을 때 이후 요청에 붙인다.
 */
public final class McpClient {

    private static final String PROTOCOL_VERSION = "2025-11-25";

    private final URI endpoint;
    private final Duration timeout;
    private final ObjectMapper mapper;
    private final HttpClient http;
    private String sessionId;

    public McpClient(URI endpoint, Duration timeout, ObjectMapper mapper) {
        this.endpoint = endpoint;
        this.timeout = timeout;
        this.mapper = mapper;
        this.http = HttpClient.newBuilder().connectTimeout(timeout).build();
    }

    public void initialize() {
        Map<String, Object> params = new LinkedHashMap<>();
        params.put("protocolVersion", PROTOCOL_VERSION);
        params.put("capabilities", Map.of());
        params.put("clientInfo", Map.of("name", "aiops-tool-runtime", "version", "1.0.0"));
        send("initialize", params);
        sendNotification("notifications/initialized");
    }

    @SuppressWarnings("unchecked")
    public List<Map<String, Object>> listTools() {
        Map<String, Object> result = send("tools/list", Map.of());
        Object tools = result.get("tools");
        if (!(tools instanceof List<?> list)) {
            return List.of();
        }
        return list.stream()
                .filter(Map.class::isInstance)
                .map(tool -> (Map<String, Object>) tool)
                .toList();
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> callTool(String name, Map<String, Object> arguments) {
        Map<String, Object> result = send("tools/call", Map.of("name", name, "arguments", arguments));
        String text = textContent(result.get("content"));
        if (Boolean.TRUE.equals(result.get("isError"))) {
            throw new IllegalStateException("MCP tool error: " + text);
        }
        Object structured = result.get("structuredContent");
        if (structured instanceof Map<?, ?> map) {
            return (Map<String, Object>) map;
        }
        return Map.of("content", text);
    }

    private static String textContent(Object content) {
        if (!(content instanceof List<?> list)) {
            return "";
        }
        StringBuilder text = new StringBuilder();
        for (Object item : list) {
            if (item instanceof Map<?, ?> map && "text".equals(map.get("type"))) {
                if (!text.isEmpty()) {
                    text.append('\n');
                }
                text.append(map.get("text"));
            }
        }
        return text.toString();
    }

    private Map<String, Object> send(String method, Map<String, Object> params) {
        String body =
                json(Map.of("jsonrpc", "2.0", "id", UUID.randomUUID().toString(), "method", method, "params", params));
        HttpRequest.Builder request = HttpRequest.newBuilder(endpoint)
                .timeout(timeout)
                .header("Content-Type", "application/json")
                .header("Accept", "application/json, text/event-stream")
                .POST(HttpRequest.BodyPublishers.ofString(body));
        if (sessionId != null) {
            request.header("Mcp-Session-Id", sessionId);
        }
        try {
            HttpResponse<String> response = http.send(request.build(), HttpResponse.BodyHandlers.ofString());
            response.headers().firstValue("Mcp-Session-Id").ifPresent(value -> sessionId = value);
            if (response.statusCode() >= 300) {
                throw new IllegalStateException("MCP " + method + " HTTP " + response.statusCode());
            }
            Map<String, Object> document = decode(response);
            if (document.get("error") instanceof Map<?, ?> error) {
                throw new IllegalStateException("MCP " + method + " error: " + error.get("message"));
            }
            Object result = document.get("result");
            if (result instanceof Map<?, ?> map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> typed = (Map<String, Object>) map;
                return typed;
            }
            return Map.of();
        } catch (IOException e) {
            throw new IllegalStateException("MCP " + method + " failed", e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("MCP " + method + " interrupted", e);
        }
    }

    private void sendNotification(String method) {
        String body = json(Map.of("jsonrpc", "2.0", "method", method));
        HttpRequest.Builder request = HttpRequest.newBuilder(endpoint)
                .timeout(timeout)
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body));
        if (sessionId != null) {
            request.header("Mcp-Session-Id", sessionId);
        }
        try {
            http.send(request.build(), HttpResponse.BodyHandlers.discarding());
        } catch (IOException e) {
            throw new IllegalStateException("MCP notification failed", e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("MCP notification interrupted", e);
        }
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> decode(HttpResponse<String> response) throws JacksonException {
        String contentType = response.headers().firstValue("Content-Type").orElse("");
        String body = response.body();
        if (contentType.contains("text/event-stream")) {
            String data = body.lines()
                    .filter(line -> line.startsWith("data:"))
                    .map(line -> line.substring(5).trim())
                    .reduce((first, second) -> second)
                    .orElse("{}");
            return mapper.readValue(data, Map.class);
        }
        return mapper.readValue(body, Map.class);
    }

    private String json(Object value) {
        try {
            return mapper.writeValueAsString(value);
        } catch (JacksonException e) {
            throw new IllegalStateException("MCP request encoding failed", e);
        }
    }
}
