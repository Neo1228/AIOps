package aiops.target.llmgateway.invocation.api;

import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelMessageRole;
import com.fasterxml.jackson.annotation.JsonIgnore;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.AssertTrue;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** 계약 {@code InvokeModelRequest}. */
public record InvokeModelRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("run_id") @NotNull UUID runId,
        @JsonProperty("reservation_id") @NotNull UUID reservationId,

        @JsonProperty("model") @NotBlank @Size(max = ModelAlias.MAX_LENGTH)
        String model,

        @JsonProperty("messages") @NotNull @Size(min = 1, max = 256)
        List<@NotNull @Valid Message> messages,

        @JsonProperty("tools") @Size(max = 64) List<@NotNull @Valid Tool> tools,
        @JsonProperty("max_output_tokens") @Min(1) Integer maxOutputTokens) {

    /** 계약 {@code ModelMessage}. role=TOOL이면 tool_call_id 필수 (계약 설명). */
    public record Message(
            @JsonProperty("role") @NotNull ModelMessageRole role,
            @JsonProperty("content") String content,
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_calls") List<@NotNull @Valid ToolCallBody> toolCalls) {

        @JsonIgnore
        @AssertTrue(message = "tool_call_id is required for role TOOL")
        public boolean isToolCallIdPresentForToolRole() {
            return role != ModelMessageRole.TOOL || (toolCallId != null && !toolCallId.isBlank());
        }
    }

    /** 계약 {@code ModelTool}. */
    public record Tool(
            @JsonProperty("tool_name") @NotNull @Pattern(regexp = "^[a-z0-9_\\-]{1,64}$")
            String toolName,

            @JsonProperty("description") String description,
            @JsonProperty("input_schema") Map<String, Object> inputSchema) {}

    /** 계약 {@code ToolCall}. 계약에 additionalProperties 제한 부재 → 추가 필드 무시. */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record ToolCallBody(
            @JsonProperty("tool_call_id") @NotNull String toolCallId,
            @JsonProperty("tool_name") @NotNull String toolName,
            @JsonProperty("arguments") @NotNull Map<String, Object> arguments) {}
}
