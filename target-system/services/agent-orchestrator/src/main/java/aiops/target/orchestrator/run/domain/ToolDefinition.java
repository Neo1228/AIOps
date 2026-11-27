package aiops.target.orchestrator.run.domain;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;

/**
 * tool-runtime 등록 툴 정의.
 *
 * @param toolName 툴 이름
 * @param description 설명. 없으면 null
 * @param inputSchema 입력 JSON Schema 객체
 */
public record ToolDefinition(String toolName, String description, Map<String, Object> inputSchema) {

    public ToolDefinition {
        Objects.requireNonNull(toolName, "toolName must not be null");
        inputSchema = Collections.unmodifiableMap(
                new LinkedHashMap<>(Objects.requireNonNull(inputSchema, "inputSchema must not be null")));
    }
}
