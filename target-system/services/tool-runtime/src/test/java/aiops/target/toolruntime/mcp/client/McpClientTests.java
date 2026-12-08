package aiops.target.toolruntime.mcp.client;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

class McpClientTests {

    private final ObjectMapper mapper = new ObjectMapper();
    private HttpServer server;
    private URI endpoint;

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/mcp", this::handle);
        server.start();
        endpoint = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/mcp");
    }

    @AfterEach
    void stopServer() {
        server.stop(0);
    }

    @Test
    void initializesListsToolsAndCallsRemoteTool() {
        McpClient client = new McpClient(endpoint, Duration.ofSeconds(2), mapper);

        client.initialize();
        List<Map<String, Object>> tools = client.listTools();

        assertThat(tools).extracting(tool -> tool.get("name")).containsExactly("echo", "extended", "bad");
        assertThat(client.callTool("echo", Map.of("text", "hi"))).containsEntry("echoed", "hi");
    }

    @Test
    void remoteToolsSkipUnsupportedSchemaAndUsePrefix() {
        McpRemoteTools remote = new McpRemoteTools(
                List.of(new McpClientProperties("demo", endpoint, "mcp_demo_", Duration.ofSeconds(2), true)), mapper);

        List<aiops.target.toolruntime.tool.domain.Tool> tools = remote.discover();

        assertThat(tools).hasSize(2);
        assertThat(tools.getFirst().name().value()).isEqualTo("mcp_demo_echo");
        assertThat(tools.getFirst().inputSchema().properties())
                .extracting(property -> property.name())
                .containsExactly("text");
        assertThat(tools.getFirst().execute(tools.getFirst().inputSchema().validate(Map.of("text", "x"))))
                .containsEntry("echoed", "x");
        assertThat(tools.get(1).inputSchema().properties())
                .extracting(property -> property.type().jsonSchemaType())
                .containsExactlyInAnyOrder("number", "boolean", "array", "array", "object");
        aiops.target.toolruntime.tool.domain.InputProperty rows = tools.get(1).inputSchema().properties().stream()
                .filter(property -> property.name().equals("rows"))
                .findFirst()
                .orElseThrow();
        assertThat(rows.itemProperties())
                .extracting(property -> property.name())
                .containsExactlyInAnyOrder("name", "scores");
        assertThat(tools.get(1)
                        .inputSchema()
                        .validate(Map.of("rows", List.of(Map.of("name", "a", "scores", List.of(1.5, 2))))))
                .isNotNull();
        assertThatThrownBy(() -> tools.get(1).inputSchema().validate(Map.of("rows", List.of(Map.of()))))
                .hasMessage("arguments.rows[0].name: is required");
    }

    @Test
    void remoteToolErrorFailsExecution() {
        McpClient client = new McpClient(endpoint, Duration.ofSeconds(2), mapper);
        client.initialize();

        assertThatThrownBy(() -> client.callTool("bad", Map.of()))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("remote failed");
    }

    private void handle(HttpExchange exchange) throws IOException {
        Map<?, ?> request = mapper.readValue(exchange.getRequestBody().readAllBytes(), Map.class);
        String method = String.valueOf(request.get("method"));
        Object id = request.get("id");
        if (method.startsWith("notifications/")) {
            exchange.sendResponseHeaders(202, -1);
            exchange.close();
            return;
        }
        Object result = switch (method) {
            case "initialize" ->
                Map.of(
                        "protocolVersion", "2025-11-25",
                        "capabilities", Map.of("tools", Map.of()),
                        "serverInfo", Map.of("name", "fake", "version", "1"));
            case "tools/list" ->
                Map.of(
                        "tools",
                        List.of(
                                Map.of(
                                        "name",
                                        "echo",
                                        "description",
                                        "echo",
                                        "inputSchema",
                                        Map.of(
                                                "type", "object",
                                                "properties",
                                                        Map.of("text", Map.of("type", "string", "description", "text")),
                                                "required", List.of("text"))),
                                Map.of(
                                        "name",
                                        "extended",
                                        "description",
                                        "extended",
                                        "inputSchema",
                                        Map.of(
                                                "type",
                                                "object",
                                                "properties",
                                                Map.of(
                                                        "ratio",
                                                        Map.of("type", "number", "minimum", 0.0, "maximum", 1.0),
                                                        "enabled",
                                                        Map.of("type", "boolean", "default", true),
                                                        "tags",
                                                        Map.of(
                                                                "type",
                                                                "array",
                                                                "items",
                                                                Map.of("type", "string"),
                                                                "maxItems",
                                                                3),
                                                        "meta",
                                                        Map.of(
                                                                "type",
                                                                "object",
                                                                "properties",
                                                                Map.of("name", Map.of("type", "string")),
                                                                "required",
                                                                List.of("name")),
                                                        "rows",
                                                        Map.of(
                                                                "type",
                                                                "array",
                                                                "items",
                                                                Map.of(
                                                                        "type",
                                                                        "object",
                                                                        "properties",
                                                                        Map.of(
                                                                                "name",
                                                                                Map.of("type", "string"),
                                                                                "scores",
                                                                                Map.of(
                                                                                        "type",
                                                                                        "array",
                                                                                        "items",
                                                                                        Map.of("type", "number"))),
                                                                        "required",
                                                                        List.of("name")))))),
                                Map.of(
                                        "name",
                                        "bad",
                                        "description",
                                        "bad",
                                        "inputSchema",
                                        Map.of(
                                                "type",
                                                "object",
                                                "properties",
                                                Map.of(
                                                        "payload",
                                                        Map.of("type", "array", "items", Map.of("type", "object")))))));
            case "tools/call" -> {
                Map<?, ?> params = (Map<?, ?>) request.get("params");
                Map<?, ?> arguments = (Map<?, ?>) params.get("arguments");
                if ("bad".equals(params.get("name"))) {
                    yield Map.of("isError", true, "content", List.of(Map.of("type", "text", "text", "remote failed")));
                }
                if ("extended".equals(params.get("name"))) {
                    yield Map.of("isError", false, "structuredContent", Map.of("ratio", arguments.get("ratio")));
                }
                yield Map.of("isError", false, "structuredContent", Map.of("echoed", arguments.get("text")));
            }
            default -> Map.of();
        };
        Map<String, Object> response = Map.of("jsonrpc", "2.0", "id", id, "result", result);
        byte[] body = mapper.writeValueAsBytes(response);
        exchange.getResponseHeaders().add("Content-Type", "application/json");
        exchange.sendResponseHeaders(200, body.length);
        exchange.getResponseBody().write(body);
        exchange.close();
    }
}
