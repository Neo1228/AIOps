package aiops.target.orchestrator.run.api;

import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.finalAnswer;
import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.toolCalls;
import static org.hamcrest.Matchers.matchesPattern;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.orchestrator.config.InMemoryApplicationConfiguration;
import aiops.target.orchestrator.run.application.AgentRunService;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.RecordingModelClient;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.orchestrator.run.infrastructure.RecordingToolClient;
import aiops.target.shared.kernel.IdempotencyKey;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

@WebMvcTest(AgentRunController.class)
@Import(InMemoryApplicationConfiguration.class)
class AgentRunControllerTests {

    private static final String UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

    @Autowired
    MockMvc mockMvc;

    @Autowired
    RecordingQuotaClient quota;

    @Autowired
    RecordingModelClient models;

    @Autowired
    RecordingToolClient tools;

    @Autowired
    InMemoryAgentRunRepository runs;

    @Autowired
    AgentRunService service;

    @AfterEach
    void resetFailures() {
        quota.failReserve(null);
        quota.failRelease(null);
    }

    private static String body(String agentId, String content) {
        return """
                {"workspace_id": "%s", "agent_id": "%s", "conversation_id": "%s", "message_id": "%s",
                 "input_messages": [{"role": "USER", "content": "%s"}]}
                """.formatted(UUID.randomUUID(), agentId, UUID.randomUUID(), UUID.randomUUID(), content);
    }

    private static String body(String content) {
        return body(InMemoryApplicationConfiguration.AGENT_ID.toString(), content);
    }

    private ResultActions create(String key, String body) throws Exception {
        return mockMvc.perform(post("/v1/agent-runs")
                .header("Idempotency-Key", key)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body));
    }

    private static ResultActions expectProblem(ResultActions result, int status, String code, String category)
            throws Exception {
        return result.andExpect(status().is(status))
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.type").value("about:blank"))
                .andExpect(jsonPath("$.status").value(status))
                .andExpect(jsonPath("$.code").value(code))
                .andExpect(jsonPath("$.category").value(category))
                .andExpect(jsonPath("$.request_id").exists());
    }

    private String runIdOf(ResultActions result) throws Exception {
        String instance = com.jayway.jsonpath.JsonPath.read(
                result.andReturn().getResponse().getContentAsString(), "$.instance");
        return instance.substring(instance.lastIndexOf('/') + 1);
    }

    @Test
    void createReturnsCompletedRunWithStepsAndLocation() throws Exception {
        models.respond(toolCalls(new TokenUsage(100, 10), new ToolCall("call_1", "calculator", Map.of())))
                .respond(finalAnswer("84", new TokenUsage(120, 4)));
        tools.respond("{\"result\":\"84\"}");

        create(UUID.randomUUID().toString(), body("12*7?"))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", matchesPattern("/v1/agent-runs/" + UUID_PATTERN)))
                .andExpect(header().exists("X-Request-Id"))
                .andExpect(jsonPath("$.run_id").value(matchesPattern(UUID_PATTERN)))
                .andExpect(jsonPath("$.status").value("COMPLETED"))
                .andExpect(jsonPath("$.output.content").value("84"))
                .andExpect(jsonPath("$.usage.input_tokens").value(220))
                .andExpect(jsonPath("$.usage.output_tokens").value(14))
                .andExpect(jsonPath("$.reservation_id").value(matchesPattern(UUID_PATTERN)))
                .andExpect(jsonPath("$.incomplete_reason").value(nullValue()))
                .andExpect(jsonPath("$.error").value(nullValue()))
                .andExpect(jsonPath("$.created_at").value("2026-11-27T10:00:00Z"))
                .andExpect(jsonPath("$.completed_at").value("2026-11-27T10:00:00Z"))
                .andExpect(jsonPath("$.steps.length()").value(3))
                .andExpect(jsonPath("$.steps[0].sequence").value(1))
                .andExpect(jsonPath("$.steps[0].kind").value("MODEL_CALL"))
                .andExpect(jsonPath("$.steps[0].model").value("aiops-chat-small"))
                .andExpect(jsonPath("$.steps[1].kind").value("TOOL_CALL"))
                .andExpect(jsonPath("$.steps[1].tool_name").value("calculator"))
                .andExpect(jsonPath("$.steps[1].status").value("COMPLETED"))
                .andExpect(jsonPath("$.steps[1].invocation_id").value(matchesPattern(UUID_PATTERN)));
    }

    @Test
    void repeatedCreateWithSameKeyReturnsSameRun() throws Exception {
        models.respond(finalAnswer("hello", new TokenUsage(10, 2)));
        String key = UUID.randomUUID().toString();
        String body = body("hi");
        String first = create(key, body).andReturn().getResponse().getContentAsString();

        create(key, body).andExpect(status().isCreated()).andExpect(content().json(first));
        expectProblem(create(key, body("other")), 422, "IDEMPOTENCY_KEY_REUSED", "POLICY_REJECTION");
    }

    @Test
    void quotaRejectionIsPropagatedAsTooManyRequests() throws Exception {
        quota.failReserve(new DownstreamRejectedException(
                Downstream.USAGE_SERVICE, "QUOTA_EXCEEDED", 429, "workspace quota exceeded"));

        ResultActions result = create(UUID.randomUUID().toString(), body("hi"));

        expectProblem(result, 429, "QUOTA_EXCEEDED", "POLICY_REJECTION");
        result.andExpect(jsonPath("$.title").value("Too Many Requests"))
                .andExpect(jsonPath("$.detail").value("workspace quota exceeded"))
                .andExpect(jsonPath("$.instance").value(matchesPattern("/v1/agent-runs/" + UUID_PATTERN)));
        mockMvc.perform(get("/v1/agent-runs/{id}", runIdOf(result)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("REJECTED"))
                .andExpect(jsonPath("$.error.code").value("QUOTA_EXCEEDED"));
    }

    @Test
    void modelTimeoutIsGatewayTimeoutWithOutcomeUnknownRun() throws Exception {
        models.fail(new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.TIMED_OUT, "upstream request timed out"));

        ResultActions result = create(UUID.randomUUID().toString(), body("hi"));

        expectProblem(result, 504, "UPSTREAM_TIMEOUT", "SYSTEM_FAILURE");
        result.andExpect(jsonPath("$.title").value("Gateway Timeout"))
                .andExpect(jsonPath("$.detail").value("upstream request timed out"));
        mockMvc.perform(get("/v1/agent-runs/{id}", runIdOf(result)))
                .andExpect(jsonPath("$.status").value("OUTCOME_UNKNOWN"))
                .andExpect(jsonPath("$.steps[0].status").value("TIMED_OUT"))
                .andExpect(jsonPath("$.completed_at").value(nullValue()));
    }

    @Test
    void replayOfRunFailedByReconciliationIsGatewayTimeoutOutcomeUnresolved() throws Exception {
        models.fail(new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.TIMED_OUT, "upstream request timed out"));
        String key = UUID.randomUUID().toString();
        String body = body("hi");
        String runId = runIdOf(create(key, body));
        AgentRun run = runs.findById(new AgentRunId(UUID.fromString(runId))).orElseThrow();
        run.failUnresolvedOutcome(InMemoryApplicationConfiguration.NOW);
        runs.update(run, AgentRunStatus.OUTCOME_UNKNOWN, ErrorDetail.OUTCOME_UNRESOLVED);

        ResultActions result = create(key, body);

        expectProblem(result, 504, "OUTCOME_UNRESOLVED", "SYSTEM_FAILURE");
        result.andExpect(jsonPath("$.title").value("Gateway Timeout"))
                .andExpect(jsonPath("$.detail").value("agent run outcome unresolved"))
                .andExpect(jsonPath("$.instance").value("/v1/agent-runs/" + runId));
    }

    @Test
    void downstreamErrorIsBadGatewayWithoutDownstreamName() throws Exception {
        models.fail(new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.ERROR_RESPONSE, "upstream responded with status 503"));

        ResultActions result = create(UUID.randomUUID().toString(), body("hi"));

        expectProblem(result, 502, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");
        result.andExpect(jsonPath("$.detail").value("upstream responded with status 503"));
        mockMvc.perform(get("/v1/agent-runs/{id}", runIdOf(result)))
                .andExpect(jsonPath("$.status").value("FAILED"))
                .andExpect(jsonPath("$.error.code").value("UPSTREAM_UNAVAILABLE"));
    }

    @Test
    void unknownAgentIsNotFound() throws Exception {
        expectProblem(
                create(UUID.randomUUID().toString(), body(UUID.randomUUID().toString(), "hi")),
                404,
                "AGENT_NOT_FOUND",
                "POLICY_REJECTION");
    }

    @Test
    void invalidRequestsAreRejected() throws Exception {
        String agent = InMemoryApplicationConfiguration.AGENT_ID.toString();
        String noMessages = """
                {"workspace_id": "%s", "agent_id": "%s", "conversation_id": "%s", "message_id": "%s",
                 "input_messages": []}
                """.formatted(UUID.randomUUID(), agent, UUID.randomUUID(), UUID.randomUUID());
        String badRole = body("x").replace("\"USER\"", "\"SYSTEM\"");
        String emptyContent = body("");
        String unknownField = body("x").replaceFirst("\\{", "{\"priority\": 1, ");
        for (String invalid : new String[] {noMessages, badRole, emptyContent, unknownField, "{"}) {
            expectProblem(create(UUID.randomUUID().toString(), invalid), 400, "INVALID_REQUEST", "POLICY_REJECTION");
        }
        expectProblem(
                mockMvc.perform(post("/v1/agent-runs")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("x"))),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
        expectProblem(create("k".repeat(129), body("x")), 400, "INVALID_REQUEST", "POLICY_REJECTION");
        expectProblem(
                mockMvc.perform(post("/v1/agent-runs")
                        .header("Idempotency-Key", "k")
                        .header("traceparent", "bad")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("x"))),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }

    @Test
    void getUnknownRunIsNotFound() throws Exception {
        String id = UUID.randomUUID().toString();
        expectProblem(mockMvc.perform(get("/v1/agent-runs/{id}", id)), 404, "AGENT_RUN_NOT_FOUND", "POLICY_REJECTION")
                .andExpect(jsonPath("$.instance").value("/v1/agent-runs/" + id));
        expectProblem(mockMvc.perform(get("/v1/agent-runs/not-a-uuid")), 400, "INVALID_REQUEST", "POLICY_REJECTION");
    }

    @Test
    void cancelOfCompletedRunIsConflict() throws Exception {
        models.respond(finalAnswer("hello", new TokenUsage(10, 2)));
        String location = create(UUID.randomUUID().toString(), body("hi"))
                .andReturn()
                .getResponse()
                .getHeader("Location");

        expectProblem(mockMvc.perform(post(location + "/cancel")), 409, "ILLEGAL_STATUS_TRANSITION", "POLICY_REJECTION")
                .andExpect(jsonPath("$.instance").value(location));
    }

    @Test
    void runCancelledDuringExecutionIsCreatedWithCancelledStatusAndCancelIsIdempotent() throws Exception {
        String key = UUID.randomUUID().toString();
        models.respondAfter(
                () -> service.cancelAgentRun(
                        runs.findByIdempotencyKey(new IdempotencyKey(key))
                                .orElseThrow()
                                .id(),
                        Optional.empty()),
                finalAnswer("late", new TokenUsage(10, 2)));

        String location = create(key, body("hi"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("CANCELLED"))
                .andExpect(jsonPath("$.output").value(nullValue()))
                .andReturn()
                .getResponse()
                .getHeader("Location");

        mockMvc.perform(post(location + "/cancel"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CANCELLED"));
    }

    @Test
    void cancelOfFailedRunIsConflict() throws Exception {
        quota.failReserve(new DownstreamFailedException(
                Downstream.USAGE_SERVICE, DownstreamFailure.TIMED_OUT, "upstream request timed out"));
        String runId = runIdOf(create(UUID.randomUUID().toString(), body("hi")));

        expectProblem(
                mockMvc.perform(post("/v1/agent-runs/{id}/cancel", runId)),
                409,
                "ILLEGAL_STATUS_TRANSITION",
                "POLICY_REJECTION");
    }
}
