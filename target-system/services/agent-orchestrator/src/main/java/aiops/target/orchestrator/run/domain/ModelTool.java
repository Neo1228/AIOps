package aiops.target.orchestrator.run.domain;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;

/**
 * 모델에 제공하는 툴 (tool-runtime {@code ToolDefinition} 기준).
 *
 * @param toolName 툴 이름
 * @param description 설명. 없으면 null
 * @param inputSchema JSON Schema 객체
 */
public record ModelTool(String toolName, String description, Map<String, Object> inputSchema) {

    public ModelTool {
        Objects.requireNonNull(toolName, "toolName must not be null");
        inputSchema = Collections.unmodifiableMap(
                new LinkedHashMap<>(Objects.requireNonNull(inputSchema, "inputSchema must not be null")));
    }
}
