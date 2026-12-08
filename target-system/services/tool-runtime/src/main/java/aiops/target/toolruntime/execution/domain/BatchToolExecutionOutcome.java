package aiops.target.toolruntime.execution.domain;

import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.Objects;

/**
 * 일괄 실행 응답 항목. COMPLETED는 실행 기록 필수, REJECTED는 실행 기록 없음·오류 코드 필수.
 *
 * @param errorCode 계약 {@code ErrorCode} 값. COMPLETED는 null
 * @param detail 호출 측에 노출 가능한 증상 (내부 예외 메시지 아님)
 */
public record BatchToolExecutionOutcome(
        String toolCallId,
        ToolName toolName,
        BatchToolExecutionStatus status,
        ToolExecution execution,
        String errorCode,
        String detail) {

    public BatchToolExecutionOutcome {
        Objects.requireNonNull(toolCallId, "toolCallId must not be null");
        Objects.requireNonNull(toolName, "toolName must not be null");
        Objects.requireNonNull(status, "status must not be null");
        if (status == BatchToolExecutionStatus.COMPLETED && execution == null) {
            throw new IllegalArgumentException("COMPLETED requires execution");
        }
        if (status == BatchToolExecutionStatus.REJECTED && execution != null) {
            throw new IllegalArgumentException("REJECTED must not carry execution");
        }
        if (status == BatchToolExecutionStatus.COMPLETED && errorCode != null) {
            throw new IllegalArgumentException("COMPLETED must not carry errorCode");
        }
        if (status != BatchToolExecutionStatus.COMPLETED && errorCode == null) {
            throw new IllegalArgumentException("non-COMPLETED requires errorCode");
        }
    }
}
