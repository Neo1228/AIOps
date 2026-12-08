package aiops.target.toolruntime.execution.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.util.Objects;

/** 일괄 실행 요청의 개별 호출. 멱등 키는 호출마다 별도. */
public record BatchToolCall(IdempotencyKey idempotencyKey, ToolExecutionRequest request) {

    public BatchToolCall {
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
        Objects.requireNonNull(request, "request must not be null");
    }
}
