package aiops.target.toolruntime.mcp.api;

import static org.hamcrest.Matchers.containsString;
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

@WebMvcTest(McpController.class)
@Import(InMemoryApplicationConfiguration.class)
class McpControllerTests {

    @Autowired
    MockMvc mockMvc;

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
                .andExpect(jsonPath("$.result.tools.length()").value(5))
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
