package aiops.target.usage.reservation.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import java.util.UUID;

/** 계약 {@code ReserveQuotaRequest}. */
public record ReserveQuotaRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("run_id") @NotNull UUID runId,
        @JsonProperty("requested_tokens") @NotNull @Min(1) Long requestedTokens) {}
