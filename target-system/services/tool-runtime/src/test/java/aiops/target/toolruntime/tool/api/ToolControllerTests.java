package aiops.target.toolruntime.tool.api;

import static org.hamcrest.Matchers.contains;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.toolruntime.config.InMemoryApplicationConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(ToolController.class)
@Import(InMemoryApplicationConfiguration.class)
class ToolControllerTests {

    @Autowired
    MockMvc mockMvc;

    @Test
    void listsRegisteredToolsWithJsonSchemaInputAndTimeout() throws Exception {
        mockMvc.perform(get("/v1/tools"))
                .andExpect(status().isOk())
                .andExpect(header().exists("X-Request-Id"))
                .andExpect(jsonPath("$.items[*].tool_name")
                        .value(contains(
                                "broken",
                                "calculator",
                                "current_time",
                                "evaluate_expressions",
                                "knowledge_search",
                                "slow")))
                .andExpect(jsonPath("$.items[1].description").isString())
                .andExpect(jsonPath("$.items[1].timeout_ms").value(1000))
                .andExpect(jsonPath("$.items[1].input_schema.type").value("object"))
                .andExpect(
                        jsonPath("$.items[1].input_schema.additionalProperties").value(false))
                .andExpect(jsonPath("$.items[1].input_schema.required[0]").value("expression"))
                .andExpect(jsonPath("$.items[1].input_schema.properties.expression.type")
                        .value("string"))
                .andExpect(jsonPath("$.items[1].input_schema.properties.expression.maxLength")
                        .value(256))
                .andExpect(jsonPath("$.items[4].input_schema.properties.top_k.default")
                        .value(3))
                .andExpect(jsonPath("$.items[5].timeout_ms").value(200));
    }
}
