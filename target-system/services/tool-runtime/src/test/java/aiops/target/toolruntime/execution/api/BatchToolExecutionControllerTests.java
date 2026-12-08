package aiops.target.toolruntime.execution.api;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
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

@WebMvcTest(BatchToolExecutionController.class)
@Import(InMemoryApplicationConfiguration.class)
class BatchToolExecutionControllerTests {

    @Autowired
    MockMvc mockMvc;

    @Test
    void executesCallsAndPreservesRequestOrder() throws Exception {
        mockMvc.perform(post("/v1/tool-executions/batch")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("""
                                {"tool_call_id": "c1", "tool_name": "calculator", "arguments": {"expression": "6*7"}, "idempotency_key": "k1"},
                                {"tool_call_id": "c2", "tool_name": "evaluate_expressions", "arguments": {"expressions": [{"expression": "1+1"}]}, "idempotency_key": "k2"}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[0].tool_call_id").value("c1"))
                .andExpect(jsonPath("$.items[0].status").value("COMPLETED"))
                .andExpect(jsonPath("$.items[0].execution.output.result").value("42"))
                .andExpect(jsonPath("$.items[1].tool_call_id").value("c2"))
                .andExpect(jsonPath("$.items[1].status").value("COMPLETED"))
                .andExpect(jsonPath("$.items[1].execution.output.succeeded").value(1));
    }

    @Test
    void returnsItemLevelRejectionWithSuccessfulSibling() throws Exception {
        mockMvc.perform(post("/v1/tool-executions/batch")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("""
                                {"tool_call_id": "bad", "tool_name": "missing", "arguments": {}, "idempotency_key": "k1"},
                                {"tool_call_id": "good", "tool_name": "calculator", "arguments": {"expression": "2+2"}, "idempotency_key": "k2"}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].status").value("REJECTED"))
                .andExpect(jsonPath("$.items[0].error.code").value("TOOL_NOT_FOUND"))
                .andExpect(jsonPath("$.items[1].status").value("COMPLETED"));
    }

    @Test
    void rejectsDuplicateCallIds() throws Exception {
        mockMvc.perform(post("/v1/tool-executions/batch")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("""
                                {"tool_call_id": "same", "tool_name": "calculator", "arguments": {"expression": "1"}, "idempotency_key": "k1"},
                                {"tool_call_id": "same", "tool_name": "calculator", "arguments": {"expression": "2"}, "idempotency_key": "k2"}
                                """)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
    }

    @Test
    void rejectsEmptyAndOversizedBatches() throws Exception {
        mockMvc.perform(post("/v1/tool-executions/batch")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
    }

    private static String body(String calls) {
        String suffix = UUID.randomUUID().toString();
        return """
                {
                  "workspace_id": "00000000-0000-4000-8000-000000000001",
                  "run_id": "00000000-0000-4000-8000-000000000201",
                  "calls": [%s]
                }
                """.formatted(
                        calls.replace("\"k1\"", "\"k1-" + suffix + "\"").replace("\"k2\"", "\"k2-" + suffix + "\""));
    }
}
