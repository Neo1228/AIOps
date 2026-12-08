package aiops.target.orchestrator.run.domain;

import java.util.Objects;

/** 일괄 실행 요청의 개별 호출. 멱등 키는 스텝 ID. */
public record ToolInvocation(ToolCall toolCall, String idempotencyKey) {

    public ToolInvocation {
        Objects.requireNonNull(toolCall, "toolCall must not be null");
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
    }
}
