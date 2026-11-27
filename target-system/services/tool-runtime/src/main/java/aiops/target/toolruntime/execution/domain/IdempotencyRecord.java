package aiops.target.toolruntime.execution.domain;

import java.util.Objects;
import java.util.Optional;

/**
 * 멱등 키 하나의 기록: 첫 요청과 완료 결과. 결과 부재 = 첫 요청 처리 중.
 *
 * <p>근거: IETF draft-ietf-httpapi-idempotency-key-header, AWS Lambda Powertools idempotency record(INPROGRESS·COMPLETED).
 */
public record IdempotencyRecord(ToolExecutionRequest request, ToolExecution execution) {

    public IdempotencyRecord {
        Objects.requireNonNull(request, "request must not be null");
    }

    public static IdempotencyRecord inProgress(ToolExecutionRequest request) {
        return new IdempotencyRecord(request, null);
    }

    public Optional<ToolExecution> completedExecution() {
        return Optional.ofNullable(execution);
    }
}
