package aiops.target.toolruntime.execution.api;

import static org.hamcrest.Matchers.matchesPattern;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.toolruntime.config.InMemoryApplicationConfiguration;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

@WebMvcTest(ToolExecutionController.class)
@Import(InMemoryApplicationConfiguration.class)
class ToolExecutionControllerTests {

    private static final String UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

    @Autowired
    MockMvc mockMvc;

    private final UUID workspaceId = UUID.randomUUID();
    private final UUID runId = UUID.randomUUID();

    private String body(String toolName, String arguments) {
        return """
                {"workspace_id": "%s", "run_id": "%s", "tool_call_id": "call_1", "tool_name": "%s", "arguments": %s}
                """.formatted(workspaceId, runId, toolName, arguments);
    }

    private ResultActions execute(String key, String body) throws Exception {
        return mockMvc.perform(post("/v1/tool-executions")
                .header("Idempotency-Key", key)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body));
    }

    private ResultActions execute(String body) throws Exception {
        return execute(UUID.randomUUID().toString(), body);
    }

    private static void expectProblem(ResultActions result, int status, String code, String category) throws Exception {
        result.andExpect(status().is(status))
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.type").value("about:blank"))
                .andExpect(jsonPath("$.status").value(status))
                .andExpect(jsonPath("$.code").value(code))
                .andExpect(jsonPath("$.category").value(category))
                .andExpect(jsonPath("$.instance").value("/v1/tool-executions"))
                .andExpect(jsonPath("$.request_id").exists());
    }

    @Test
    void executesCalculatorAndReturnsCompletedExecution() throws Exception {
        execute(body("calculator", "{\"expression\": \"(12.5 + 7) * 4 / 3\"}"))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", matchesPattern("/v1/tool-executions/" + UUID_PATTERN)))
                .andExpect(header().exists("X-Request-Id"))
                .andExpect(jsonPath("$.invocation_id").value(matchesPattern(UUID_PATTERN)))
                .andExpect(jsonPath("$.run_id").value(runId.toString()))
                .andExpect(jsonPath("$.tool_call_id").value("call_1"))
                .andExpect(jsonPath("$.tool_name").value("calculator"))
                .andExpect(jsonPath("$.status").value("COMPLETED"))
                .andExpect(jsonPath("$.output.result").value("26"))
                .andExpect(jsonPath("$.started_at").value("2026-11-27T10:00:00Z"))
                .andExpect(jsonPath("$.completed_at").value("2026-11-27T10:00:00Z"));
    }

    @Test
    void executesKnowledgeSearch() throws Exception {
        execute(body("knowledge_search", "{\"query\": \"quota exceeded\", \"top_k\": 2}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.output.query").value("quota exceeded"))
                .andExpect(jsonPath("$.output.results.length()").value(2))
                .andExpect(jsonPath("$.output.results[0].document_id").value("quota-policy"))
                .andExpect(jsonPath("$.output.results[0].section").value("Quota exceeded"))
                .andExpect(jsonPath("$.output.results[0].score").isNumber())
                .andExpect(jsonPath("$.output.results[0].snippet").isString());
    }

    @Test
    void executesCurrentTime() throws Exception {
        execute(body("current_time", "{\"timezone\": \"Asia/Seoul\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.output.local_time").value("2026-11-27T19:00:00+09:00"))
                .andExpect(jsonPath("$.output.utc_time").value("2026-11-27T10:00:00Z"));
    }

    @Test
    void rejectsToolOutsideAllowlist() throws Exception {
        ResultActions result = execute(body("shell_exec", "{}"));

        expectProblem(result, 404, "TOOL_NOT_FOUND", "POLICY_REJECTION");
        result.andExpect(jsonPath("$.title").value("Not Found"))
                .andExpect(jsonPath("$.detail").value("tool is not registered: shell_exec"));
    }

    @Test
    void rejectsArgumentsViolatingToolSchema() throws Exception {
        String[][] cases = {
            {"calculator", "{}", "arguments.expression: is required"},
            {"calculator", "{\"expression\": 1}", "arguments.expression: must be a string"},
            {"calculator", "{\"expression\": \"1\", \"mode\": \"x\"}", "arguments.mode: is not allowed"},
            {"knowledge_search", "{\"query\": \"q\", \"top_k\": 11}", "arguments.top_k: must be between 1 and 10"},
            {"calculator", "{\"expression\": \"1/0\"}", "arguments.expression: divides by zero"},
            {"current_time", "{\"timezone\": \"Mars/Olympus\"}", "arguments.timezone: is not a supported time zone"},
        };
        for (String[] c : cases) {
            ResultActions result = execute(body(c[0], c[1]));
            expectProblem(result, 422, "INVALID_TOOL_INPUT", "POLICY_REJECTION");
            result.andExpect(jsonPath("$.title").value("Unprocessable Content"))
                    .andExpect(jsonPath("$.detail").value(c[2]));
        }
    }

    @Test
    void mapsExecutionTimeoutToGatewayTimeout() throws Exception {
        ResultActions result = execute(body("slow", "{}"));

        expectProblem(result, 504, "TOOL_EXECUTION_TIMEOUT", "SYSTEM_FAILURE");
        result.andExpect(jsonPath("$.title").value("Gateway Timeout"))
                .andExpect(jsonPath("$.detail").value("tool execution timed out"));
    }

    @Test
    void mapsToolErrorToBadGateway() throws Exception {
        ResultActions result = execute(body("broken", "{}"));

        expectProblem(result, 502, "TOOL_EXECUTION_FAILED", "SYSTEM_FAILURE");
        result.andExpect(jsonPath("$.detail").value("tool execution failed"));
    }

    @Test
    void replaysSameKeyAndBodyAndRejectsDifferentBody() throws Exception {
        String key = UUID.randomUUID().toString();
        String first = execute(key, body("calculator", "{\"expression\": \"2*21\"}"))
                .andExpect(status().isCreated())
                .andReturn()
                .getResponse()
                .getContentAsString();

        execute(key, body("calculator", "{\"expression\": \"2*21\"}"))
                .andExpect(status().isCreated())
                .andExpect(content().json(first));
        expectProblem(
                execute(key, body("calculator", "{\"expression\": \"2*22\"}")),
                422,
                "IDEMPOTENCY_KEY_REUSED",
                "POLICY_REJECTION");
    }

    @Test
    void rejectsRequestsOutsideApiContract() throws Exception {
        String missingRun = """
                {"workspace_id": "%s", "tool_call_id": "c", "tool_name": "calculator", "arguments": {}}
                """.formatted(workspaceId);
        String unknownField = body("calculator", "{}").replace("}\n", ", \"priority\": 1}\n");
        String[] bodies = {
            missingRun,
            unknownField,
            body("Calculator", "{}"),
            body("calculator", "[1]"),
            body("calculator", "\"1+1\""),
            body("calculator", "null"),
            body("calculator", "{}").replace("call_1", ""),
            body("calculator", "{}").replace("call_1", "c".repeat(65)),
            "{"
        };
        for (String body : bodies) {
            expectProblem(execute(body), 400, "INVALID_REQUEST", "POLICY_REJECTION");
        }
    }

    @Test
    void requiresValidIdempotencyKey() throws Exception {
        expectProblem(
                mockMvc.perform(post("/v1/tool-executions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("calculator", "{\"expression\": \"1\"}"))),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
        expectProblem(
                execute("k".repeat(129), body("calculator", "{\"expression\": \"1\"}")),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }

    @Test
    void echoesRequestIdInProblem() throws Exception {
        mockMvc.perform(post("/v1/tool-executions")
                        .header("Idempotency-Key", "k-1")
                        .header("X-Request-Id", "req-123")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("shell_exec", "{}")))
                .andExpect(status().isNotFound())
                .andExpect(header().string("X-Request-Id", "req-123"))
                .andExpect(jsonPath("$.request_id").value("req-123"));
    }
}
