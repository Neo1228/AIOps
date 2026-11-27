package aiops.target.orchestrator.run.domain;

import java.time.Duration;
import java.util.List;

/** tool-runtime 툴 포트. 실패: {@link DownstreamFailedException}, {@link DownstreamRejectedException}. */
public interface ToolClient {

    /** 등록 툴 목록 ({@code listTools}). */
    List<ToolDefinition> listTools(PropagationContext context, Duration timeout);

    /** 툴 실행 ({@code executeTool}). 멱등 키: 스텝 ID. */
    ToolResult executeTool(
            WorkspaceId workspaceId,
            AgentRunId runId,
            ToolCall toolCall,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout);
}
