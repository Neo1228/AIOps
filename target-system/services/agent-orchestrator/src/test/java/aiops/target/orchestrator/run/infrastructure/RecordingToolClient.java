package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolClient;
import aiops.target.orchestrator.run.domain.ToolDefinition;
import aiops.target.orchestrator.run.domain.ToolResult;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;

/** 테스트 대역 툴 클라이언트: 고정 툴 목록, 순서대로 정해진 실행 결과(또는 예외), 호출 기록. */
public final class RecordingToolClient implements ToolClient {

    /** 실행 기록. */
    public record Execution(ToolCall toolCall, String idempotencyKey, Duration timeout) {}

    public static final List<ToolDefinition> DEFINITIONS = List.of(
            new ToolDefinition(
                    "calculator",
                    "Evaluates an arithmetic expression",
                    Map.of("type", "object", "required", List.of("expression"))),
            new ToolDefinition("knowledge_search", "Searches bundled documents", Map.of("type", "object")),
            new ToolDefinition("current_time", "Returns the current time", Map.of("type", "object")));

    public final List<Execution> executions = new CopyOnWriteArrayList<>();
    public final AtomicInteger listCalls = new AtomicInteger();

    private final Deque<Object> script = new ArrayDeque<>();
    private volatile RuntimeException listFailure;

    /** 다음 실행 결과: 툴 결과 JSON 문자열. */
    public synchronized RecordingToolClient respond(String output) {
        script.add(output);
        return this;
    }

    public synchronized RecordingToolClient fail(RuntimeException failure) {
        script.add(failure);
        return this;
    }

    public void failList(RuntimeException failure) {
        this.listFailure = failure;
    }

    @Override
    public List<ToolDefinition> listTools(PropagationContext context, Duration timeout) {
        listCalls.incrementAndGet();
        if (listFailure != null) {
            throw listFailure;
        }
        return DEFINITIONS;
    }

    @Override
    public ToolResult executeTool(
            WorkspaceId workspaceId,
            AgentRunId runId,
            ToolCall toolCall,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout) {
        executions.add(new Execution(toolCall, idempotencyKey, timeout));
        Object next;
        synchronized (this) {
            next = script.poll();
        }
        if (next == null) {
            throw new IllegalStateException("no scripted tool result left");
        }
        if (next instanceof RuntimeException failure) {
            throw failure;
        }
        return new ToolResult(UUID.randomUUID(), (String) next);
    }
}
