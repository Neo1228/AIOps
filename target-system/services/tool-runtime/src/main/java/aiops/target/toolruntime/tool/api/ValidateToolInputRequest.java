package aiops.target.toolruntime.tool.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.NotNull;
import java.util.Map;

/** 계약 {@code ValidateToolInputRequest}. */
public record ValidateToolInputRequest(
        @JsonProperty("arguments") @NotNull Map<String, Object> arguments) {}
