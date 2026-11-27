package aiops.target.toolruntime.tool.domain;

import java.util.Objects;

/** 레지스트리 등록 툴: 정의(timeout 포함)와 실행 구현의 쌍. */
public record RegisteredTool(ToolDefinition definition, Tool tool) {

    public RegisteredTool {
        Objects.requireNonNull(definition, "definition must not be null");
        Objects.requireNonNull(tool, "tool must not be null");
    }
}
