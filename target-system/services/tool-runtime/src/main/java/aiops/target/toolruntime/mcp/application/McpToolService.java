package aiops.target.toolruntime.mcp.application;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.toolruntime.execution.application.ToolExecutionService;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionFailedException;
import aiops.target.toolruntime.execution.domain.ToolExecutionQueueFullException;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.execution.domain.ToolExecutionTimeoutException;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.ToolDefinition;
import aiops.target.toolruntime.tool.domain.ToolNotFoundException;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;

/**
 * MCP {@code tools/list}·{@code tools/call} 유스케이스. 기존 툴 레지스트리와 실행 서비스를 그대로 사용한다.
 *
 * <p>MCP 호출에는 에이전트 Run 문맥이 없으므로 작업 공간·Run·툴 호출 ID를 호출마다 생성한다. 실행 결과는 MCP
 * {@code CallToolResult}로 변환하고, 실행 실패·timeout은 {@code isError: true}로 반환한다. 미등록 툴·입력 위반은
 * 프로토콜 오류({@code -32602})다.
 */
public final class McpToolService {

    private final ToolRegistry registry;
    private final ToolExecutionService executions;

    public McpToolService(ToolRegistry registry, ToolExecutionService executions) {
        this.registry = Objects.requireNonNull(registry, "registry must not be null");
        this.executions = Objects.requireNonNull(executions, "executions must not be null");
    }

    /** MCP {@code tools/list} 결과의 {@code tools} 배열. */
    public List<Map<String, Object>> listTools() {
        List<Map<String, Object>> tools = new ArrayList<>();
        for (ToolDefinition definition : registry.listTools()) {
            Map<String, Object> tool = new LinkedHashMap<>();
            tool.put("name", definition.name().value());
            tool.put("description", definition.description());
            tool.put("inputSchema", definition.inputSchema().toJsonSchema());
            tools.add(tool);
        }
        return tools;
    }

    /** MCP {@code tools/call} 결과. */
    public Map<String, Object> callTool(String name, Map<String, Object> arguments) {
        if (name == null || name.isBlank()) {
            throw new McpProtocolException(-32602, "tools/call.params.name is required");
        }
        if (arguments == null) {
            throw new McpProtocolException(-32602, "tools/call.params.arguments must be an object");
        }
        String callId = "mcp-" + UUID.randomUUID();
        aiops.target.toolruntime.tool.domain.ToolName toolName;
        try {
            toolName = new aiops.target.toolruntime.tool.domain.ToolName(name);
        } catch (IllegalArgumentException e) {
            throw new McpProtocolException(-32602, e.getMessage());
        }
        ToolExecutionRequest request =
                new ToolExecutionRequest(UUID.randomUUID(), UUID.randomUUID(), callId, toolName, arguments);
        try {
            ToolExecution execution = executions.executeTool(new IdempotencyKey(callId), request);
            return result(execution.output(), false, null);
        } catch (ToolNotFoundException | InvalidToolInputException e) {
            throw new McpProtocolException(-32602, e.getMessage());
        } catch (ToolExecutionFailedException | ToolExecutionTimeoutException | ToolExecutionQueueFullException e) {
            return result(Map.of(), true, e.getMessage());
        }
    }

    private static Map<String, Object> result(Map<String, Object> structured, boolean isError, String message) {
        Map<String, Object> result = new LinkedHashMap<>();
        String text = message == null ? "tool execution completed" : message;
        result.put("content", List.of(Map.of("type", "text", "text", text)));
        if (!isError) {
            result.put("structuredContent", structured);
        }
        result.put("isError", isError);
        return result;
    }
}
