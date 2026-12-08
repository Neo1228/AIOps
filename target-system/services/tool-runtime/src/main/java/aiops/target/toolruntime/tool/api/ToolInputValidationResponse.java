package aiops.target.toolruntime.tool.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.Map;

/** 계약 {@code ToolInputValidation}. 검증·기본값 적용을 마친 입력. */
public record ToolInputValidationResponse(
        @JsonProperty("tool_name") String toolName,
        @JsonProperty("arguments") Map<String, Object> arguments) {}
