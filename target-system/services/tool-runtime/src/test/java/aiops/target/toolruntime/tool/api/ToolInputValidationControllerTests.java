package aiops.target.toolruntime.tool.api;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.toolruntime.config.InMemoryApplicationConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(ToolInputValidationController.class)
@Import(InMemoryApplicationConfiguration.class)
class ToolInputValidationControllerTests {

    @Autowired
    MockMvc mockMvc;

    @Test
    void validatesAndAppliesDefaultsWithoutExecuting() throws Exception {
        mockMvc.perform(post("/v1/tools/{name}/validate", "knowledge_search")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"arguments": {"query": "quota"}}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.tool_name").value("knowledge_search"))
                .andExpect(jsonPath("$.arguments.query").value("quota"))
                .andExpect(jsonPath("$.arguments.top_k").value(3));
    }

    @Test
    void validatesObjectArrayItemsAndNestedDefaults() throws Exception {
        mockMvc.perform(post("/v1/tools/{name}/validate", "evaluate_expressions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"arguments": {"expressions": [
                                  {"expression": "1+2"},
                                  {"expression": "3*4", "label": "product"}
                                ]}}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.arguments.expressions[0].label").value(""))
                .andExpect(jsonPath("$.arguments.expressions[0].expression").value("1+2"))
                .andExpect(jsonPath("$.arguments.expressions[1].label").value("product"));
    }

    @Test
    void rejectsSchemaViolationWithNestedPath() throws Exception {
        mockMvc.perform(post("/v1/tools/{name}/validate", "evaluate_expressions")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"arguments": {"expressions": [{"label": "missing"}]}}
                                """))
                .andExpect(status().isUnprocessableContent())
                .andExpect(jsonPath("$.code").value("INVALID_TOOL_INPUT"))
                .andExpect(jsonPath("$.detail").value("arguments.expressions[0].expression: is required"));
    }

    @Test
    void rejectsUnknownTool() throws Exception {
        mockMvc.perform(post("/v1/tools/{name}/validate", "missing")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"arguments": {}}
                                """))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("TOOL_NOT_FOUND"));
    }

    @Test
    void rejectsMissingArguments() throws Exception {
        mockMvc.perform(post("/v1/tools/{name}/validate", "calculator")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
    }
}
