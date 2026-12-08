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

    /**
     * 여러 툴 호출을 병렬 실행 ({@code executeToolBatch}). 결과는 요청 순서. 개별 거절·실패는 항목 상태로 반환하고, 요청 전송
     * 자체의 시스템 장애만 {@link DownstreamFailedException}.
     */
    List<ToolBatchResult> executeTools(
            WorkspaceId workspaceId,
            AgentRunId runId,
            List<ToolInvocation> invocations,
            PropagationContext context,
            Duration timeout);
}
