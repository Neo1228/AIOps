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
    private final String authorization;
    private final HttpClient http;
    private final Object initialization = new Object();
    private volatile String sessionId;
    private volatile boolean initialized;
    private volatile int initializations;

    public McpClient(URI endpoint, Duration timeout, ObjectMapper mapper) {
        this(endpoint, timeout, mapper, null);
    }

    public McpClient(URI endpoint, Duration timeout, ObjectMapper mapper, String authorization) {
        this.endpoint = endpoint;
        this.timeout = timeout;
        this.mapper = mapper;
        this.authorization = authorization == null || authorization.isBlank() ? null : authorization;
        this.http = HttpClient.newBuilder().connectTimeout(timeout).build();
    }

    /** 세션 초기화. 이미 초기화됐으면 아무 것도 하지 않는다 (동시 호출 안전). */
    public void initialize() {
        ensureInitialized();
    }

    private void ensureInitialized() {
        if (initialized) {
            return;
        }
        synchronized (initialization) {
            if (initialized) {
                return;
            }
            Map<String, Object> params = new LinkedHashMap<>();
            params.put("protocolVersion", PROTOCOL_VERSION);
            params.put("capabilities", Map.of());
            params.put("clientInfo", Map.of("name", "aiops-tool-runtime", "version", "1.0.0"));
            send("initialize", params);
            sendNotification("notifications/initialized");
            initialized = true;
            initializations++;
        }
    }

    /** 세션 만료 시 재초기화 후 목록을 1회 재시도한다. */
    @SuppressWarnings("unchecked")
    public List<Map<String, Object>> listTools() {
        ensureInitialized();
        try {
            return listToolsOnce();
        } catch (McpSessionExpiredException e) {
            invalidateSession();
            ensureInitialized();
            return listToolsOnce();
        }
    }

    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> listToolsOnce() {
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

    /** 리소스 목록. */
    @SuppressWarnings("unchecked")
    public List<Map<String, Object>> listResources() {
        ensureInitialized();
        Map<String, Object> result = send("resources/list", Map.of());
        Object resources = result.get("resources");
        if (!(resources instanceof List<?> list)) {
            return List.of();
        }
        return list.stream()
                .filter(Map.class::isInstance)
                .map(resource -> (Map<String, Object>) resource)
                .toList();
    }

    /** 리소스 읽기. 결과의 {@code contents} 목록을 반환. */
    public List<Map<String, Object>> readResource(String uri) {
        ensureInitialized();
        Map<String, Object> result = send("resources/read", Map.of("uri", uri));
        return contents(result, "contents");
    }

    /** 프롬프트 목록. */
    @SuppressWarnings("unchecked")
    public List<Map<String, Object>> listPrompts() {
        ensureInitialized();
        Map<String, Object> result = send("prompts/list", Map.of());
        Object prompts = result.get("prompts");
        if (!(prompts instanceof List<?> list)) {
            return List.of();
        }
        return list.stream()
                .filter(Map.class::isInstance)
                .map(prompt -> (Map<String, Object>) prompt)
                .toList();
    }

    /** 프롬프트 조회. */
    public Map<String, Object> getPrompt(String name, Map<String, Object> arguments) {
        ensureInitialized();
        return send("prompts/get", Map.of("name", name, "arguments", arguments));
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> contents(Map<String, Object> result, String key) {
        Object value = result.get(key);
        if (!(value instanceof List<?> list)) {
            return List.of();
        }
        return list.stream()
                .filter(Map.class::isInstance)
                .map(item -> (Map<String, Object>) item)
                .toList();
    }

    /** 툴 실행. 부수 효과 가능성이 있어 세션 만료 시 자동 재시도하지 않는다. */
    @SuppressWarnings("unchecked")
    public Map<String, Object> callTool(String name, Map<String, Object> arguments) {
        ensureInitialized();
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
        String session = sessionId;
        if (session != null) {
            request.header("Mcp-Session-Id", session);
        }
        applyAuthorization(request);
        try {
            HttpResponse<String> response = http.send(request.build(), HttpResponse.BodyHandlers.ofString());
            response.headers().firstValue("Mcp-Session-Id").ifPresent(value -> sessionId = value);
            if (response.statusCode() == 404 && session != null) {
                invalidateSession();
                throw new McpSessionExpiredException(method);
            }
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
        String session = sessionId;
        if (session != null) {
            request.header("Mcp-Session-Id", session);
        }
        applyAuthorization(request);
        try {
            http.send(request.build(), HttpResponse.BodyHandlers.discarding());
        } catch (IOException e) {
            throw new IllegalStateException("MCP notification failed", e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("MCP notification interrupted", e);
        }
    }

    private void applyAuthorization(HttpRequest.Builder request) {
        if (authorization != null) {
            request.header("Authorization", authorization);
        }
    }

    private void invalidateSession() {
        sessionId = null;
        initialized = false;
    }

    /** 지금까지 성공한 초기화 횟수 (관측·시험). */
    public int initializations() {
        return initializations;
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
