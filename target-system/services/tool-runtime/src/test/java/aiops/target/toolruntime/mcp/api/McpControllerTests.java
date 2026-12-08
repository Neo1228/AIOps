package aiops.target.toolruntime.mcp.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.toolruntime.config.InMemoryApplicationConfiguration;
import aiops.target.toolruntime.mcp.application.McpSubscriptionService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(McpController.class)
@Import(InMemoryApplicationConfiguration.class)
class McpControllerTests {

    @Autowired
    MockMvc mockMvc;

    @Autowired
    McpSubscriptionService subscriptions;

    private String request(String id, String method, String params) {
        return """
                {"jsonrpc":"2.0","id":%s,"method":"%s","params":%s}
                """.formatted(id, method, params);
    }

    @Test
    void initializeReturnsProtocolAndToolCapability() throws Exception {
        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("\"1\"", "initialize", "{}")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.jsonrpc").value("2.0"))
                .andExpect(jsonPath("$.id").value("1"))
                .andExpect(jsonPath("$.result.protocolVersion").value("2026-07-28"))
                .andExpect(jsonPath("$.result.capabilities.tools.listChanged").value(false))
                .andExpect(jsonPath("$.result.serverInfo.name").value("aiops-tool-runtime"));
    }

    @Test
    void negotiatesClientSupportedProtocolVersion() throws Exception {
        mockMvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(request("6", "initialize", """
                                {"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"sdk","version":"2.3.0"}}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.protocolVersion").value("2025-11-25"));
    }

    @Test
    void listsToolsWithInputSchema() throws Exception {
        mockMvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(request("2", "tools/list", "{}")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.tools.length()").value(6))
                .andExpect(jsonPath("$.result.tools[?(@.name == 'calculator')].inputSchema.type")
                        .value("object"));
    }

    @Test
    void callsToolAndReturnsStructuredContent() throws Exception {
        mockMvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(request("3", "tools/call", """
                                {"name":"calculator","arguments":{"expression":"12*7"}}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.isError").value(false))
                .andExpect(jsonPath("$.result.structuredContent.result").value("84"))
                .andExpect(jsonPath("$.result.content[0].type").value("text"));
    }

    @Test
    void unknownToolIsProtocolError() throws Exception {
        mockMvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(request("4", "tools/call", """
                                {"name":"shell_exec","arguments":{}}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.error.code").value(-32602))
                .andExpect(jsonPath("$.error.message").value(containsString("shell_exec")));
    }

    @Test
    void listsAndRendersPrompts() throws Exception {
        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("7", "prompts/list", "{}")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.prompts.length()").value(2))
                .andExpect(jsonPath("$.result.prompts[0].name").value("analyze-incident"));

        mockMvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(request("8", "prompts/get", """
                                {"name":"analyze-incident","arguments":{"incident_id":"INC-1"}}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.messages[0].content.text").value(containsString("INC-1")));
    }

    @Test
    void listsAndReadsKnowledgeResources() throws Exception {
        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("9", "resources/list", "{}")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.resources[0].uri").value(containsString("aiops://knowledge/")));

        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("10", "resources/read", """
                                {"uri":"aiops://knowledge/tool-catalog"}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.contents[0].mimeType").value("text/markdown"))
                .andExpect(jsonPath("$.result.contents[0].text").value(containsString("#")));
    }

    @Test
    void subscribesAndUnsubscribesToResource() throws Exception {
        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("11", "resources/subscribe", """
                                {"uri":"aiops://knowledge/tool-catalog"}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result").exists());
        assertThat(subscriptions.subscribed("aiops://knowledge/tool-catalog")).isTrue();

        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("12", "resources/unsubscribe", """
                                {"uri":"aiops://knowledge/tool-catalog"}
                                """)))
                .andExpect(status().isOk());
        assertThat(subscriptions.subscribed("aiops://knowledge/tool-catalog")).isFalse();
    }

    @Test
    void rejectsSubscriptionToUnknownResource() throws Exception {
        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("13", "resources/subscribe", """
                                {"uri":"aiops://knowledge/missing"}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.error.code").value(-32602));
    }

    @Test
    void toolFailureIsResultWithIsError() throws Exception {
        mockMvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(request("5", "tools/call", """
                                {"name":"broken","arguments":{}}
                                """)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result.isError").value(true))
                .andExpect(jsonPath("$.result.content[0].type").value("text"));
    }

    @Test
    void notificationIsAcceptedWithoutBody() throws Exception {
        mockMvc.perform(post("/mcp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(request("null", "notifications/initialized", "{}")))
                .andExpect(status().isAccepted());
    }
}
