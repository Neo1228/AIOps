package aiops.target.toolruntime.tool.domain;

import aiops.target.shared.kernel.ToolName;
import java.time.Duration;
import java.util.Objects;

/** 툴 정의: 이름, 설명, 입력 스키마, 실행 timeout. 계약 {@code ToolDefinition}. */
public record ToolDefinition(ToolName name, String description, InputSchema inputSchema, Duration timeout) {

    public ToolDefinition {
        Objects.requireNonNull(name, "name must not be null");
        Objects.requireNonNull(description, "description must not be null");
        Objects.requireNonNull(inputSchema, "inputSchema must not be null");
        Objects.requireNonNull(timeout, "timeout must not be null");
        if (timeout.toMillis() < 1) {
            throw new IllegalArgumentException("timeout must be at least 1ms");
        }
    }
}
