package aiops.target.toolruntime.tool.api;

import aiops.target.toolruntime.tool.domain.ToolDefinition;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.Map;

/** 계약 {@code ToolDefinition}. */
public record ToolDefinitionResponse(
        @JsonProperty("tool_name") String toolName,
        @JsonProperty("description") String description,
        @JsonProperty("input_schema") Map<String, Object> inputSchema,
        @JsonProperty("timeout_ms") long timeoutMs) {

    static ToolDefinitionResponse from(ToolDefinition definition) {
        return new ToolDefinitionResponse(
                definition.name().value(),
                definition.description(),
                definition.inputSchema().toJsonSchema(),
                definition.timeout().toMillis());
    }
}
