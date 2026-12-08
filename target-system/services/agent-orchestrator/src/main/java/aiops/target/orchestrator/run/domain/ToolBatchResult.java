package aiops.target.orchestrator.run.domain;

import java.util.Objects;

/**
 * 일괄 실행 항목 결과. COMPLETED는 결과 필수·오류 없음, 나머지는 오류 필수.
 *
 * @param result COMPLETED 결과. 그 밖 상태는 null
 * @param error 거절·실패·timeout 오류. COMPLETED는 null
 */
public record ToolBatchResult(ToolCall toolCall, ToolBatchStatus status, ToolResult result, ErrorDetail error) {

    public ToolBatchResult {
        Objects.requireNonNull(toolCall, "toolCall must not be null");
        Objects.requireNonNull(status, "status must not be null");
        if (status == ToolBatchStatus.COMPLETED) {
            Objects.requireNonNull(result, "COMPLETED requires result");
            if (error != null) {
                throw new IllegalArgumentException("COMPLETED must not carry error");
            }
        } else if (error == null) {
            throw new IllegalArgumentException("non-COMPLETED requires error");
        }
    }
}
