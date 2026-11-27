package aiops.target.llmgateway.invocation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.llmgateway.invocation.domain.FinishReason;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelCompletion;
import aiops.target.llmgateway.invocation.domain.ModelMessage;
import aiops.target.llmgateway.invocation.domain.ModelMessageRole;
import aiops.target.llmgateway.invocation.domain.ModelNotFoundException;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ModelProviderFailedException;
import aiops.target.llmgateway.invocation.domain.ModelTool;
import aiops.target.llmgateway.invocation.domain.ProviderFailure;
import aiops.target.llmgateway.invocation.domain.TokenUsage;
import aiops.target.llmgateway.invocation.domain.ToolCall;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** 실제 HTTP 왕복 검증: 프로세스 내 HTTP 서버(JDK {@code com.sun.net.httpserver})가 제공자 역할. */
class HttpModelProviderTests {

    private static final Duration READ_TIMEOUT = Duration.ofMillis(300);
    private static final Traceparent TRACEPARENT =
            new Traceparent("00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01");
    private static final ModelPrompt PROMPT = new ModelPrompt(
            new ModelAlias("aiops-chat-small"),
            List.of(
                    new ModelMessage(ModelMessageRole.SYSTEM, "be brief", null, null),
                    new ModelMessage(ModelMessageRole.USER, "2+2?", null, null),
                    new ModelMessage(
                            ModelMessageRole.ASSISTANT,
                            null,
                            null,
                            List.of(new ToolCall("call_1", "calculator", Map.of("expression", "2+2")))),
                    new ModelMessage(ModelMessageRole.TOOL, "4", "call_1", null)),
            List.of(new ModelTool(
                    "calculator",
                    "arithmetic",
                    Map.of("type", "object", "properties", Map.of("expression", Map.of())))),
            64);

    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final List<Captured> requests = new CopyOnWriteArrayList<>();
    private HttpServer server;
    private volatile Responder responder;
    /** 지연 응답의 대기 해제. 시간 경과가 아니라 테스트가 풀어준다 (클라이언트 read timeout만 시간을 잰다). */
    private final CountDownLatch release = new CountDownLatch(1);

    private record Captured(String path, String traceparent, JsonNode body) {}

    @FunctionalInterface
    private interface Responder {
        void respond(HttpExchange exchange) throws IOException, InterruptedException;
    }

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setExecutor(Executors.newCachedThreadPool());
        server.createContext("/", exchange -> {
            try (exchange) {
                byte[] body = exchange.getRequestBody().readAllBytes();
                requests.add(new Captured(
                        exchange.getRequestURI().getPath(),
                        exchange.getRequestHeaders().getFirst("traceparent"),
                        jsonMapper.readTree(body)));
                responder.respond(exchange);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        });
        server.start();
    }

    @AfterEach
    void stopServer() {
        release.countDown();
        server.stop(0);
    }

    private HttpModelProvider provider() {
        URI baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/");
        return new HttpModelProvider(baseUrl, Duration.ofMillis(500), READ_TIMEOUT);
    }

    private static Responder json(int status, String body) {
        return json(status, body, Map.of());
    }

    private static Responder json(int status, String body, Map<String, String> headers) {
        return exchange -> {
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            headers.forEach((name, value) -> exchange.getResponseHeaders().add(name, value));
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
        };
    }

    private static final String STOP_RESPONSE = """
            {"id": "chatcmpl-1", "object": "chat.completion", "model": "aiops-chat-small",
             "choices": [{"index": 0, "message": {"role": "assistant", "content": "4"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 21, "completion_tokens": 2, "total_tokens": 23}}
            """;

    @Test
    void sendsChatCompletionsRequestWithAliasToolsAndTraceparent() {
        responder = json(200, STOP_RESPONSE);

        provider().complete(PROMPT, Optional.of(TRACEPARENT));

        assertThat(requests).singleElement().satisfies(request -> {
            assertThat(request.path()).isEqualTo("/v1/chat/completions");
            assertThat(request.traceparent()).isEqualTo(TRACEPARENT.value());
            JsonNode body = request.body();
            assertThat(body.get("model").asString()).isEqualTo("aiops-chat-small");
            assertThat(body.get("stream").asBoolean()).isFalse();
            assertThat(body.get("max_tokens").asInt()).isEqualTo(64);
            assertThat(body.get("messages").findValuesAsString("role"))
                    .containsExactly("system", "user", "assistant", "tool");
            JsonNode assistantCall =
                    body.get("messages").get(2).get("tool_calls").get(0);
            assertThat(assistantCall.get("id").asString()).isEqualTo("call_1");
            assertThat(assistantCall.get("type").asString()).isEqualTo("function");
            assertThat(assistantCall.get("function").get("name").asString()).isEqualTo("calculator");
            assertThat(jsonMapper.readTree(
                            assistantCall.get("function").get("arguments").asString()))
                    .isEqualTo(jsonMapper.readTree("{\"expression\": \"2+2\"}"));
            assertThat(body.get("messages").get(3).get("tool_call_id").asString())
                    .isEqualTo("call_1");
            JsonNode tool = body.get("tools").get(0);
            assertThat(tool.get("type").asString()).isEqualTo("function");
            assertThat(tool.get("function").get("name").asString()).isEqualTo("calculator");
            assertThat(tool.get("function").get("parameters").get("type").asString())
                    .isEqualTo("object");
        });
    }

    @Test
    void mapsStopResponseToCompletion() {
        responder = json(200, STOP_RESPONSE);

        ModelCompletion completion = provider().complete(PROMPT, Optional.empty());

        assertThat(completion)
                .isEqualTo(new ModelCompletion(
                        "aiops-chat-small", FinishReason.STOP, "4", List.of(), new TokenUsage(21, 2)));
        assertThat(requests.getFirst().traceparent()).isNull();
    }

    @Test
    void takesUpstreamModelFromProviderHeader() {
        responder = json(200, STOP_RESPONSE, Map.of(HttpModelProvider.UPSTREAM_MODEL_HEADER, "qwen2.5:1.5b"));

        ModelCompletion completion = provider().complete(PROMPT, Optional.empty());

        assertThat(completion.responseModel()).isEqualTo("qwen2.5:1.5b");
    }

    @Test
    void fallsBackToRequestAliasWhenUpstreamModelHeaderIsBlank() {
        responder = json(200, STOP_RESPONSE, Map.of(HttpModelProvider.UPSTREAM_MODEL_HEADER, " "));

        assertThat(provider().complete(PROMPT, Optional.empty()).responseModel())
                .isEqualTo("aiops-chat-small");
    }

    @Test
    void passesToolCallsThroughWithParsedArguments() {
        responder = json(200, """
                {"model": "aiops-chat-small",
                 "choices": [{"message": {"role": "assistant", "content": "",
                   "tool_calls": [{"id": "call_9", "type": "function",
                     "function": {"name": "calculator", "arguments": "{\\"expression\\": \\"6*7\\"}"}}]},
                   "finish_reason": "tool_calls"}],
                 "usage": {"prompt_tokens": 30, "completion_tokens": 9}}
                """);

        ModelCompletion completion = provider().complete(PROMPT, Optional.empty());

        assertThat(completion.finishReason()).isEqualTo(FinishReason.TOOL_CALLS);
        assertThat(completion.content()).isNull();
        assertThat(completion.toolCalls())
                .containsExactly(new ToolCall("call_9", "calculator", Map.of("expression", "6*7")));
        assertThat(completion.usage()).isEqualTo(new TokenUsage(30, 9));
    }

    @Test
    void timesOutWhenProviderRespondsAfterReadTimeoutWithoutRetry() {
        responder = exchange -> {
            release.await();
            json(200, STOP_RESPONSE).respond(exchange);
        };

        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.TIMED_OUT));
        assertThat(requests).hasSize(1);
    }

    @Test
    void succeedsOnNextRequestAfterTimedOutExchange() {
        HttpModelProvider provider = provider();
        responder = exchange -> {
            release.await();
            json(200, STOP_RESPONSE).respond(exchange);
        };
        assertThatThrownBy(() -> provider.complete(PROMPT, Optional.empty()))
                .isInstanceOf(ModelProviderFailedException.class);

        responder = json(200, STOP_RESPONSE);

        assertThat(provider.complete(PROMPT, Optional.empty()).content()).isEqualTo("4");
    }

    @Test
    void timesOutWhenResponseBodyStallsAfterHeaders() {
        responder = exchange -> {
            byte[] bytes = STOP_RESPONSE.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, bytes.length);
            exchange.getResponseBody().write(bytes, 0, 10);
            exchange.getResponseBody().flush();
            release.await();
            exchange.getResponseBody().write(bytes, 10, bytes.length - 10);
        };

        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.TIMED_OUT));
    }

    @Test
    void reportsUnavailableWhenConnectionIsRefused() throws IOException {
        int closedPort;
        try (ServerSocket socket = new ServerSocket(0)) {
            closedPort = socket.getLocalPort();
        }
        HttpModelProvider provider = new HttpModelProvider(
                URI.create("http://127.0.0.1:" + closedPort), Duration.ofMillis(500), READ_TIMEOUT);

        assertThatThrownBy(() -> provider.complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.UNAVAILABLE));
    }

    @Test
    void mapsModelNotFoundResponseToPolicyRejection() {
        responder = json(404, """
                {"error": {"message": "The model 'x' does not exist", "type": "invalid_request_error",
                 "param": "model", "code": "model_not_found"}}
                """);

        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelNotFoundException.class,
                        e -> assertThat(e.model()).isEqualTo(new ModelAlias("aiops-chat-small")));
    }

    @Test
    void mapsProviderErrorStatusesWithoutRetry() {
        assertFailure(503, ProviderFailure.UNAVAILABLE);
        assertFailure(504, ProviderFailure.TIMED_OUT);
        assertFailure(500, ProviderFailure.ERROR_RESPONSE);
        assertFailure(502, ProviderFailure.ERROR_RESPONSE);
        assertFailure(404, ProviderFailure.ERROR_RESPONSE);
        assertThat(requests).hasSize(5);
    }

    @Test
    void rejectsUnreadableOrIncompleteResponses() {
        responder = json(200, "not json");
        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.ERROR_RESPONSE));

        responder = json(
                200,
                "{\"model\": \"m\", \"choices\": [{\"message\": {\"content\": \"x\"}, \"finish_reason\": \"stop\"}]}");
        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.ERROR_RESPONSE));

        responder = json(200, STOP_RESPONSE, Map.of(HttpModelProvider.UPSTREAM_MODEL_HEADER, "m".repeat(129)));
        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.ERROR_RESPONSE));

        responder = json(200, STOP_RESPONSE.replace("\"stop\"", "\"content_filter\""));
        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(ProviderFailure.ERROR_RESPONSE));
    }

    @Test
    void returnsEmptyContentWhenStopResponseHasNullContent() {
        responder = json(200, STOP_RESPONSE.replace("\"content\": \"4\"", "\"content\": null"));

        assertThat(provider().complete(PROMPT, Optional.empty()).content()).isEmpty();
    }

    private void assertFailure(int status, ProviderFailure expected) {
        responder = json(status, "{\"error\": {\"message\": \"x\", \"type\": \"server_error\", \"code\": \"x\"}}");
        assertThatThrownBy(() -> provider().complete(PROMPT, Optional.empty()))
                .isInstanceOfSatisfying(
                        ModelProviderFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(expected));
    }
}
