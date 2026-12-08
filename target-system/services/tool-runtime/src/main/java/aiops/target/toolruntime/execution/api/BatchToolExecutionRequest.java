package aiops.target.toolruntime.execution.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** 계약 {@code BatchToolExecutionRequest}. 호출마다 멱등 키를 가진다. */
public record BatchToolExecutionRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("run_id") @NotNull UUID runId,

        @JsonProperty("calls") @NotNull @Size(min = 1, max = 16)
        List<@Valid Call> calls) {

    /** 일괄 실행의 개별 호출. */
    public record Call(
            @JsonProperty("tool_call_id") @NotNull @Size(min = 1, max = 64)
            String toolCallId,

            @JsonProperty("tool_name") @NotNull @Pattern(regexp = "^[a-z0-9_\\-]{1,64}$")
            String toolName,

            @JsonProperty("arguments") @NotNull Map<String, Object> arguments,

            @JsonProperty("idempotency_key") @NotBlank @Size(max = 128)
            String idempotencyKey) {}
}
