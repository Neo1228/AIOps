package aiops.target.toolruntime.mcp.client;

import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.Map;
import java.util.Objects;

/** 외부 MCP 서버의 툴 하나를 로컬 {@link Tool}로 노출. 실행은 원격 {@code tools/call}로 위임한다. */
public final class McpRemoteTool implements Tool {

    private final ToolName name;
    private final String remoteName;
    private final String description;
    private final InputSchema inputSchema;
    private final McpClient client;

    public McpRemoteTool(
            ToolName name, String remoteName, String description, InputSchema inputSchema, McpClient client) {
        this.name = Objects.requireNonNull(name, "name must not be null");
        this.remoteName = Objects.requireNonNull(remoteName, "remoteName must not be null");
        this.description = Objects.requireNonNull(description, "description must not be null");
        this.inputSchema = Objects.requireNonNull(inputSchema, "inputSchema must not be null");
        this.client = Objects.requireNonNull(client, "client must not be null");
    }

    @Override
    public ToolName name() {
        return name;
    }

    @Override
    public String description() {
        return description;
    }

    @Override
    public InputSchema inputSchema() {
        return inputSchema;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        return client.callTool(remoteName, arguments.asMap());
    }
}
