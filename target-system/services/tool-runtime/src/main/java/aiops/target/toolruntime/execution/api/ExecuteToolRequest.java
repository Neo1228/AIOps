package aiops.target.toolruntime.execution.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.Map;
import java.util.UUID;

/** 계약 {@code ExecuteToolRequest}. {@code arguments}의 툴별 검증은 유스케이스 담당 (422). */
public record ExecuteToolRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("run_id") @NotNull UUID runId,

        @JsonProperty("tool_call_id") @NotNull @Size(min = 1, max = 64)
        String toolCallId,

        @JsonProperty("tool_name") @NotNull @Pattern(regexp = "^[a-z0-9_\\-]{1,64}$")
        String toolName,

        @JsonProperty("arguments") @NotNull Map<String, Object> arguments) {}
