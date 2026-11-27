package aiops.target.llmgateway.invocation.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.matchesPattern;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.llmgateway.config.FixedProviderApplicationConfiguration;
import aiops.target.llmgateway.invocation.domain.FinishReason;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelCompletion;
import aiops.target.llmgateway.invocation.domain.ModelNotFoundException;
import aiops.target.llmgateway.invocation.domain.ModelProviderFailedException;
import aiops.target.llmgateway.invocation.domain.ProviderFailure;
import aiops.target.llmgateway.invocation.domain.TokenUsage;
import aiops.target.llmgateway.invocation.domain.ToolCall;
import aiops.target.llmgateway.invocation.infrastructure.FixedModelProvider;
import aiops.target.llmgateway.invocation.infrastructure.RecordingModelUsageEventPublisher;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

@WebMvcTest(ModelInvocationController.class)
@Import(FixedProviderApplicationConfiguration.class)
class ModelInvocationControllerTests {

    private static final String UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
    private static final String TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01";

    @Autowired
    MockMvc mockMvc;

    @Autowired
    FixedModelProvider provider;

    @Autowired
    RecordingModelUsageEventPublisher publisher;

    UUID runId;
    String key;

    /** 테스트 간 멱등 기록 공유 → 멱등 키·run을 테스트마다 새로 생성. */
    @BeforeEach
    void setUp() {
        provider.respondWith(FixedModelProvider.DEFAULT_COMPLETION);
        runId = UUID.randomUUID();
        key = "key-" + UUID.randomUUID();
    }

    private String body(String content) {
        return """
                {"workspace_id": "%s", "run_id": "%s", "reservation_id": "%s", "model": "aiops-chat-small",
                 "messages": [{"role": "USER", "content": "%s"}],
                 "tools": [{"tool_name": "calculator", "description": "arithmetic",
                            "input_schema": {"type": "object"}}],
                 "max_output_tokens": 64}
                """.formatted(UUID.randomUUID(), runId, UUID.randomUUID(), content);
    }

    private ResultActions invoke(String idempotencyKey, String body) throws Exception {
        return mockMvc.perform(post("/v1/model-invocations")
                .header("Idempotency-Key", idempotencyKey)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body));
    }

    private static void expectProblem(ResultActions result, int status, String code, String category) throws Exception {
        result.andExpect(status().is(status))
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.type").value("about:blank"))
                .andExpect(jsonPath("$.status").value(status))
                .andExpect(jsonPath("$.code").value(code))
                .andExpect(jsonPath("$.category").value(category))
                .andExpect(jsonPath("$.instance").value("/v1/model-invocations"))
                .andExpect(jsonPath("$.request_id").exists());
    }

    @Test
    void invokeReturnsCreatedInvocationWithLocation() throws Exception {
        invoke(key, body("2+2?"))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", matchesPattern("/v1/model-invocations/" + UUID_PATTERN)))
                .andExpect(header().exists("X-Request-Id"))
                .andExpect(jsonPath("$.invocation_id").value(matchesPattern(UUID_PATTERN)))
                .andExpect(jsonPath("$.run_id").value(runId.toString()))
                .andExpect(jsonPath("$.model").value("aiops-chat-small"))
                .andExpect(jsonPath("$.status").value("COMPLETED"))
                .andExpect(jsonPath("$.finish_reason").value("STOP"))
                .andExpect(jsonPath("$.output.content").value("4"))
                .andExpect(jsonPath("$.output.tool_calls").isEmpty())
                .andExpect(jsonPath("$.usage.input_tokens").value(12))
                .andExpect(jsonPath("$.usage.output_tokens").value(3))
                .andExpect(jsonPath("$.started_at").value("2026-11-27T10:00:00Z"))
                .andExpect(jsonPath("$.completed_at").value("2026-11-27T10:00:00Z"));
    }

    @Test
    void invokePassesToolCallsThroughWithNullContent() throws Exception {
        provider.respondWith(new ModelCompletion(
                "aiops-chat-small",
                FinishReason.TOOL_CALLS,
                null,
                List.of(new ToolCall("call_1", "calculator", Map.of("expression", "2+2"))),
                new TokenUsage(30, 9)));

        invoke(key, body("2+2?"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.finish_reason").value("TOOL_CALLS"))
                .andExpect(jsonPath("$.output.content").value(nullValue()))
                .andExpect(jsonPath("$.output.tool_calls[0].tool_call_id").value("call_1"))
                .andExpect(jsonPath("$.output.tool_calls[0].tool_name").value("calculator"))
                .andExpect(
                        jsonPath("$.output.tool_calls[0].arguments.expression").value("2+2"));
    }

    @Test
    void invokeForwardsTraceparentToProviderAndEvent() throws Exception {
        mockMvc.perform(post("/v1/model-invocations")
                        .header("Idempotency-Key", key)
                        .header("traceparent", TRACEPARENT)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("2+2?")))
                .andExpect(status().isCreated());

        assertThat(provider.calls().getLast().traceparent())
                .hasValueSatisfying(t -> assertThat(t.value()).isEqualTo(TRACEPARENT));
        assertThat(publisher.published().getLast().traceparent())
                .hasValueSatisfying(t -> assertThat(t.value()).isEqualTo(TRACEPARENT));
    }

    @Test
    void invokeReplaysSameResultForSameKeyAndBody() throws Exception {
        String body = body("2+2?");
        String first = invoke(key, body).andReturn().getResponse().getHeader("Location");

        invoke(key, body).andExpect(status().isCreated()).andExpect(header().string("Location", first));
    }

    @Test
    void invokeRejectsSameKeyWithDifferentBody() throws Exception {
        invoke(key, body("2+2?")).andExpect(status().isCreated());

        expectProblem(invoke(key, body("3+3?")), 422, "IDEMPOTENCY_KEY_REUSED", "POLICY_REJECTION");
    }

    @Test
    void invokeMapsProviderTimeoutToGatewayTimeout() throws Exception {
        provider.failWith(new ModelProviderFailedException(ProviderFailure.TIMED_OUT, "upstream request timed out"));

        expectProblem(invoke(key, body("2+2?")), 504, "UPSTREAM_TIMEOUT", "SYSTEM_FAILURE");
    }

    @Test
    void invokeMapsConnectionFailureToServiceUnavailable() throws Exception {
        provider.failWith(new ModelProviderFailedException(ProviderFailure.UNAVAILABLE, "upstream connection failed"));

        expectProblem(invoke(key, body("2+2?")), 503, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");
    }

    @Test
    void invokeMapsProviderErrorResponseToBadGateway() throws Exception {
        provider.failWith(
                new ModelProviderFailedException(ProviderFailure.ERROR_RESPONSE, "upstream responded with status 500"));

        expectProblem(invoke(key, body("2+2?")), 502, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");
    }

    @Test
    void invokeMapsUnknownModelToPolicyRejection() throws Exception {
        provider.failWith(new ModelNotFoundException(new ModelAlias("aiops-chat-small")));

        expectProblem(invoke(key, body("2+2?")), 404, "MODEL_NOT_FOUND", "POLICY_REJECTION");
    }

    @Test
    void invokeRejectsMissingIdempotencyKey() throws Exception {
        expectProblem(
                mockMvc.perform(post("/v1/model-invocations")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("2+2?"))),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }

    @Test
    void invokeRejectsMalformedTraceparent() throws Exception {
        expectProblem(
                mockMvc.perform(post("/v1/model-invocations")
                        .header("Idempotency-Key", key)
                        .header("traceparent", "not-a-traceparent")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("2+2?"))),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }

    @Test
    void invokeRejectsBodiesOutsideContract() throws Exception {
        String valid = body("2+2?");
        List<String> invalidBodies = List.of(
                valid.replace("\"max_output_tokens\": 64", "\"max_output_tokens\": 64, \"temperature\": 1"),
                valid.replace("[{\"role\": \"USER\", \"content\": \"2+2?\"}]", "[]"),
                valid.replace("\"USER\"", "\"user\""),
                valid.replace("\"aiops-chat-small\"", "\"\""),
                valid.replace("\"calculator\"", "\"Calculator!\""),
                valid.replace("\"max_output_tokens\": 64", "\"max_output_tokens\": 0"),
                valid.replace(
                        "{\"role\": \"USER\", \"content\": \"2+2?\"}", "{\"role\": \"TOOL\", \"content\": \"4\"}"));
        int callsBefore = provider.calls().size();
        for (String invalid : invalidBodies) {
            expectProblem(invoke("key-" + UUID.randomUUID(), invalid), 400, "INVALID_REQUEST", "POLICY_REJECTION");
        }
        assertThat(provider.calls()).hasSize(callsBefore);
    }
}
