package aiops.target.orchestrator.run.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.ModelCompletion;
import aiops.target.orchestrator.run.domain.ModelFinishReason;
import aiops.target.orchestrator.run.domain.ModelMessage;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.ModelTool;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolBatchStatus;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolDefinition;
import aiops.target.orchestrator.run.domain.ToolInvocation;
import aiops.target.orchestrator.run.domain.ToolResult;
import aiops.target.orchestrator.run.domain.WorkspaceId;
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
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** 실제 HTTP 왕복 검증: 프로세스 내 HTTP 서버(JDK {@code com.sun.net.httpserver})가 하위 서비스 역할. */
class HttpDownstreamClientsTests {

    private static final Duration CONNECT = Duration.ofMillis(500);
    private static final Duration READ = Duration.ofMillis(400);
    private static final Duration LONG = Duration.ofSeconds(5);
    private static final String TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01";
    private static final WorkspaceId WORKSPACE = new WorkspaceId(UUID.randomUUID());
    private static final PropagationContext CONTEXT = new PropagationContext(Optional.of(TRACEPARENT), WORKSPACE);
    private static final AgentRunId RUN = AgentRunId.newId();

    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final List<Captured> requests = new CopyOnWriteArrayList<>();
    private HttpServer server;
    private volatile Responder responder;
    /** 지연 응답의 대기 해제. 시간 경과가 아니라 테스트가 풀어준다 (클라이언트 timeout만 시간을 잰다). */
    private final CountDownLatch release = new CountDownLatch(1);

    private record Captured(String method, String path, Map<String, String> headers, String body) {

        JsonNode json(JsonMapper mapper) {
            return mapper.readTree(body);
        }
    }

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
                String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
                Map<String, String> headers = new java.util.TreeMap<>(String.CASE_INSENSITIVE_ORDER);
                exchange.getRequestHeaders().forEach((name, values) -> headers.put(name, values.getFirst()));
                requests.add(new Captured(
                        exchange.getRequestMethod(), exchange.getRequestURI().getPath(), headers, body));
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

    private URI baseUrl() {
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
    }

    private static Responder json(int status, String body) {
        return exchange -> {
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders()
                    .set("Content-Type", status >= 400 ? "application/problem+json" : "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
        };
    }

    private HttpQuotaClient quota() {
        return new HttpQuotaClient(baseUrl(), CONNECT, READ);
    }

    @Test
    void reserveSendsContractBodyAndPropagationHeaders() {
        UUID reservationId = UUID.randomUUID();
        responder = json(201, "{\"reservation_id\": \"" + reservationId + "\", \"status\": \"RESERVED\"}");

        ReservationId result = quota().reserveQuota(WORKSPACE, RUN, 4000, "agent-run-" + RUN, CONTEXT, LONG);

        assertThat(result.value()).isEqualTo(reservationId);
        Captured request = requests.getFirst();
        assertThat(request.method()).isEqualTo("POST");
        assertThat(request.path()).isEqualTo("/v1/quota-reservations");
        assertThat(request.headers())
                .containsEntry("Idempotency-Key", "agent-run-" + RUN)
                .containsEntry("traceparent", TRACEPARENT)
                .containsEntry("baggage", "workspace_id=" + WORKSPACE)
                .containsEntry("Content-Type", "application/json");
        JsonNode body = request.json(jsonMapper);
        assertThat(body.get("workspace_id").asString()).isEqualTo(WORKSPACE.toString());
        assertThat(body.get("run_id").asString()).isEqualTo(RUN.toString());
        assertThat(body.get("requested_tokens").asLong()).isEqualTo(4000);
    }

    @Test
    void captureAndReleaseUseReservationPaths() {
        responder = json(200, "{\"status\": \"CAPTURED\"}");
        ReservationId id = new ReservationId(UUID.randomUUID());

        quota().captureReservation(id, new TokenUsage(120, 30), CONTEXT);
        quota().releaseReservation(id, CONTEXT);

        assertThat(requests.get(0).path()).isEqualTo("/v1/quota-reservations/" + id + "/capture");
        assertThat(requests.get(0).json(jsonMapper).get("input_tokens").asLong())
                .isEqualTo(120);
        assertThat(requests.get(0).json(jsonMapper).get("output_tokens").asLong())
                .isEqualTo(30);
        assertThat(requests.get(1).path()).isEqualTo("/v1/quota-reservations/" + id + "/release");
        assertThat(requests.get(1).body()).isEmpty();
    }

    @Test
    void problemWithCodeIsPolicyRejection() {
        responder = json(429, "{\"code\": \"QUOTA_EXCEEDED\", \"detail\": \"workspace quota exceeded\"}");

        assertThatThrownBy(() -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG))
                .isInstanceOfSatisfying(DownstreamRejectedException.class, e -> {
                    assertThat(e.downstream()).isEqualTo(Downstream.USAGE_SERVICE);
                    assertThat(e.code()).isEqualTo("QUOTA_EXCEEDED");
                    assertThat(e.httpStatus()).isEqualTo(429);
                    assertThat(e.getMessage()).isEqualTo("workspace quota exceeded");
                });
    }

    @Test
    void serverErrorsAreClassifiedBySymptom() {
        responder = json(503, "{\"code\": \"INTERNAL_ERROR\"}");
        assertFailure(
                () -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.ERROR_RESPONSE);

        responder = json(504, "{\"code\": \"UPSTREAM_TIMEOUT\"}");
        assertFailure(() -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.TIMED_OUT);

        responder = json(400, "not json");
        assertFailure(
                () -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.ERROR_RESPONSE);

        responder = json(201, "not json");
        assertFailure(
                () -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.ERROR_RESPONSE);
    }

    @Test
    void slowResponseTimesOutAtSmallerOfReadTimeoutAndRemainingTime() {
        responder = exchange -> {
            release.await();
            json(201, "{}").respond(exchange);
        };

        long started = System.nanoTime();
        assertFailure(
                () -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, Duration.ofMillis(100)),
                DownstreamFailure.TIMED_OUT);
        long remainingBound = Duration.ofNanos(System.nanoTime() - started).toMillis();

        started = System.nanoTime();
        assertFailure(() -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.TIMED_OUT);
        long readBound = Duration.ofNanos(System.nanoTime() - started).toMillis();

        assertThat(remainingBound).isLessThan(READ.toMillis());
        assertThat(readBound).isGreaterThanOrEqualTo(READ.toMillis()).isLessThan(1_500);
    }

    @Test
    void exhaustedDeadlineFailsWithoutSendingRequest() {
        responder = json(201, "{}");

        assertFailure(
                () -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, Duration.ZERO),
                DownstreamFailure.TIMED_OUT);
        assertThat(requests).isEmpty();
    }

    @Test
    void refusedConnectionIsConnectionFailure() throws IOException {
        int closedPort;
        try (ServerSocket socket = new ServerSocket(0)) {
            closedPort = socket.getLocalPort();
        }
        HttpQuotaClient client = new HttpQuotaClient(URI.create("http://127.0.0.1:" + closedPort), CONNECT, READ);

        assertFailure(
                () -> client.reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.CONNECTION_FAILED);
    }

    @Test
    void closedConnectionWithoutResponseIsNoResponse() {
        responder = exchange -> exchange.close();

        assertFailure(() -> quota().reserveQuota(WORKSPACE, RUN, 1, "k", CONTEXT, LONG), DownstreamFailure.NO_RESPONSE);
    }

    @Test
    void modelInvocationSendsMessagesAndToolsAndParsesToolCalls() {
        UUID invocationId = UUID.randomUUID();
        responder = json(201, """
                {"invocation_id": "%s", "run_id": "%s", "model": "aiops-chat-small", "status": "COMPLETED",
                 "finish_reason": "TOOL_CALLS",
                 "output": {"content": null, "tool_calls": [
                   {"tool_call_id": "call_1", "tool_name": "calculator", "arguments": {"expression": "12*7"}}]},
                 "usage": {"input_tokens": 120, "output_tokens": 15}}
                """.formatted(invocationId, RUN));
        ToolCall previous = new ToolCall("call_0", "current_time", Map.of());
        ModelPrompt prompt = new ModelPrompt(
                WORKSPACE,
                RUN,
                new ReservationId(UUID.randomUUID()),
                "aiops-chat-small",
                List.of(
                        ModelMessage.system("be brief"),
                        ModelMessage.assistantToolCalls(List.of(previous)),
                        ModelMessage.toolResult("call_0", "{\"time\":\"10:00\"}")),
                List.of(new ModelTool("calculator", "arithmetic", Map.of("type", "object"))),
                256);

        ModelCompletion completion =
                new HttpModelClient(baseUrl(), CONNECT, READ).invokeModel(prompt, "step-1", CONTEXT, LONG);

        assertThat(completion.invocationId()).isEqualTo(invocationId);
        assertThat(completion.model()).isEqualTo("aiops-chat-small");
        assertThat(completion.isFinalAnswer()).isFalse();
        assertThat(completion.toolCalls())
                .containsExactly(new ToolCall("call_1", "calculator", Map.of("expression", "12*7")));
        assertThat(completion.usage()).isEqualTo(new TokenUsage(120, 15));
        Captured request = requests.getFirst();
        assertThat(request.path()).isEqualTo("/v1/model-invocations");
        assertThat(request.headers()).containsEntry("Idempotency-Key", "step-1");
        JsonNode body = request.json(jsonMapper);
        assertThat(body.get("model").asString()).isEqualTo("aiops-chat-small");
        assertThat(body.get("max_output_tokens").asInt()).isEqualTo(256);
        assertThat(body.get("messages").get(0).get("role").asString()).isEqualTo("SYSTEM");
        assertThat(body.get("messages").get(1).has("content")).isFalse();
        assertThat(body.get("messages")
                        .get(1)
                        .get("tool_calls")
                        .get(0)
                        .get("tool_name")
                        .asString())
                .isEqualTo("current_time");
        assertThat(body.get("messages").get(2).get("role").asString()).isEqualTo("TOOL");
        assertThat(body.get("messages").get(2).get("tool_call_id").asString()).isEqualTo("call_0");
        assertThat(body.get("tools").get(0).get("input_schema").get("type").asString())
                .isEqualTo("object");
    }

    @Test
    void modelResponseWithoutUsageIsErrorResponse() {
        responder = json(
                201,
                "{\"invocation_id\": \"%s\", \"model\": \"m\", \"output\": {\"content\": \"x\"}}"
                        .formatted(UUID.randomUUID()));
        ModelPrompt prompt = new ModelPrompt(
                WORKSPACE,
                RUN,
                new ReservationId(UUID.randomUUID()),
                "m",
                List.of(ModelMessage.system("s")),
                List.of(),
                1);

        assertFailure(
                () -> new HttpModelClient(baseUrl(), CONNECT, READ).invokeModel(prompt, "k", CONTEXT, LONG),
                DownstreamFailure.ERROR_RESPONSE);
    }

    @Test
    void modelResponseWithLengthFinishReasonIsOutputLimitReached() {
        responder = json(201, """
                {"invocation_id": "%s", "model": "aiops-chat-small", "finish_reason": "LENGTH",
                 "output": {"content": "partial", "tool_calls": []},
                 "usage": {"input_tokens": 10, "output_tokens": 256}}
                """.formatted(UUID.randomUUID()));

        ModelCompletion completion =
                new HttpModelClient(baseUrl(), CONNECT, READ).invokeModel(minimalPrompt(), "k", CONTEXT, LONG);

        assertThat(completion.finishReason()).isEqualTo(ModelFinishReason.LENGTH);
        assertThat(completion.isFinalAnswer()).isTrue();
        assertThat(completion.isOutputLimitReached()).isTrue();
        assertThat(completion.content()).isEqualTo("partial");
    }

    @Test
    void modelResponseWithMissingUnknownOrInconsistentFinishReasonIsErrorResponse() {
        for (String finishReason :
                List.of("", "\"finish_reason\": \"CONTENT_FILTER\",", "\"finish_reason\": \"TOOL_CALLS\",")) {
            responder = json(
                    201,
                    ("{\"invocation_id\": \"%s\", \"model\": \"m\", " + finishReason
                                    + " \"output\": {\"content\": \"x\", \"tool_calls\": []},"
                                    + " \"usage\": {\"input_tokens\": 1, \"output_tokens\": 1}}")
                            .formatted(UUID.randomUUID()));

            assertFailure(
                    () -> new HttpModelClient(baseUrl(), CONNECT, READ)
                            .invokeModel(minimalPrompt(), "k", CONTEXT, LONG),
                    DownstreamFailure.ERROR_RESPONSE);
        }
    }

    private static ModelPrompt minimalPrompt() {
        return new ModelPrompt(
                WORKSPACE,
                RUN,
                new ReservationId(UUID.randomUUID()),
                "m",
                List.of(ModelMessage.system("s")),
                List.of(),
                1);
    }

    @Test
    void toolClientListsDefinitionsAndSerializesExecutionOutput() {
        UUID invocationId = UUID.randomUUID();
        responder = exchange -> {
            if (exchange.getRequestMethod().equals("GET")) {
                json(200, """
                        {"items": [{"tool_name": "calculator", "description": "math",
                                    "input_schema": {"type": "object"}, "timeout_ms": 1000}]}
                        """).respond(exchange);
            } else {
                json(201, """
                        {"invocation_id": "%s", "tool_call_id": "call_1", "tool_name": "calculator",
                         "status": "COMPLETED", "output": {"result": "84"}}
                        """.formatted(invocationId)).respond(exchange);
            }
        };
        HttpToolClient client = new HttpToolClient(baseUrl(), CONNECT, READ);

        List<ToolDefinition> definitions = client.listTools(CONTEXT, LONG);
        ToolResult result = client.executeTool(
                WORKSPACE,
                RUN,
                new ToolCall("call_1", "calculator", Map.of("expression", "12*7")),
                "step-2",
                CONTEXT,
                LONG);

        assertThat(definitions).singleElement().satisfies(definition -> {
            assertThat(definition.toolName()).isEqualTo("calculator");
            assertThat(definition.inputSchema()).containsEntry("type", "object");
        });
        assertThat(result.invocationId()).isEqualTo(invocationId);
        assertThat(result.output()).isEqualTo("{\"result\":\"84\"}");
        Captured execution = requests.get(1);
        assertThat(execution.path()).isEqualTo("/v1/tool-executions");
        assertThat(execution.headers()).containsEntry("Idempotency-Key", "step-2");
        JsonNode body = execution.json(jsonMapper);
        assertThat(body.get("tool_call_id").asString()).isEqualTo("call_1");
        assertThat(body.get("arguments").get("expression").asString()).isEqualTo("12*7");
    }

    @Test
    void toolClientSendsBatchAndMapsItemStatuses() {
        UUID invocationId = UUID.randomUUID();
        responder = json(200, """
                {"items": [
                  {"tool_call_id": "call_1", "tool_name": "calculator", "status": "COMPLETED",
                   "execution": {"invocation_id": "%s", "output": {"result": "84"}}},
                  {"tool_call_id": "call_2", "tool_name": "calculator", "status": "REJECTED",
                   "error": {"code": "INVALID_TOOL_INPUT", "detail": "expression: required"}}
                ]}
                """.formatted(invocationId));

        List<aiops.target.orchestrator.run.domain.ToolBatchResult> results = new HttpToolClient(
                        baseUrl(), CONNECT, READ)
                .executeTools(
                        WORKSPACE,
                        RUN,
                        List.of(
                                new ToolInvocation(
                                        new ToolCall("call_1", "calculator", Map.of("expression", "12*7")), "step-a"),
                                new ToolInvocation(new ToolCall("call_2", "calculator", Map.of()), "step-b")),
                        CONTEXT,
                        LONG);

        assertThat(results)
                .extracting(result -> result.status())
                .containsExactly(ToolBatchStatus.COMPLETED, ToolBatchStatus.REJECTED);
        assertThat(results.get(0).result().output()).isEqualTo("{\"result\":\"84\"}");
        assertThat(results.get(1).error().code()).isEqualTo("INVALID_TOOL_INPUT");
        Captured batch = requests.getFirst();
        assertThat(batch.path()).isEqualTo("/v1/tool-executions/batch");
        assertThat(batch.headers()).doesNotContainKey("Idempotency-Key");
        JsonNode calls = batch.json(jsonMapper).get("calls");
        assertThat(calls.size()).isEqualTo(2);
        assertThat(calls.get(0).get("idempotency_key").asString()).isEqualTo("step-a");
        assertThat(calls.get(1).get("tool_call_id").asString()).isEqualTo("call_2");
    }

    @Test
    void toolInputRejectionIsPolicyRejection() {
        responder = json(422, "{\"code\": \"INVALID_TOOL_INPUT\", \"detail\": \"expression: required\"}");

        assertThatThrownBy(() -> new HttpToolClient(baseUrl(), CONNECT, READ)
                        .executeTool(WORKSPACE, RUN, new ToolCall("c", "calculator", Map.of()), "k", CONTEXT, LONG))
                .isInstanceOfSatisfying(DownstreamRejectedException.class, e -> {
                    assertThat(e.downstream()).isEqualTo(Downstream.TOOL_RUNTIME);
                    assertThat(e.code()).isEqualTo("INVALID_TOOL_INPUT");
                });
    }

    private static void assertFailure(Runnable call, DownstreamFailure expected) {
        assertThatThrownBy(call::run)
                .isInstanceOfSatisfying(
                        DownstreamFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(expected));
    }
}
