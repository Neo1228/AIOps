package aiops.target.toolruntime.execution.domain;

import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;

/**
 * 툴 실행 요청 (계약 {@code ExecuteToolRequest}). 멱등 키 재사용 판정의 비교 대상: 전체 필드 일치 = 같은 요청.
 *
 * @param toolCallId 모델 응답의 툴 호출 ID (1~64자)
 * @param arguments 스키마 검증 전 원본 입력 (null 값 허용)
 */
public record ToolExecutionRequest(
        UUID workspaceId, UUID runId, String toolCallId, ToolName toolName, Map<String, Object> arguments) {

    public static final int TOOL_CALL_ID_MAX_LENGTH = 64;

    public ToolExecutionRequest {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(toolCallId, "toolCallId must not be null");
        Objects.requireNonNull(toolName, "toolName must not be null");
        Objects.requireNonNull(arguments, "arguments must not be null");
        if (toolCallId.isEmpty() || toolCallId.length() > TOOL_CALL_ID_MAX_LENGTH) {
            throw new IllegalArgumentException("toolCallId must be 1.." + TOOL_CALL_ID_MAX_LENGTH + " chars");
        }
        arguments = Collections.unmodifiableMap(new LinkedHashMap<>(arguments));
    }
}
