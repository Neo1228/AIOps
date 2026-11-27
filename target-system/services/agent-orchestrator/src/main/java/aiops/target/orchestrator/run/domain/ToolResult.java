package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.UUID;

/**
 * 툴 실행 결과 (tool-runtime {@code ToolExecution}).
 *
 * @param invocationId 툴 실행 ID
 * @param output 툴 결과 JSON 객체의 직렬화 문자열 (TOOL 메시지 본문)
 */
public record ToolResult(UUID invocationId, String output) {

    public ToolResult {
        Objects.requireNonNull(invocationId, "invocationId must not be null");
        Objects.requireNonNull(output, "output must not be null");
    }
}
