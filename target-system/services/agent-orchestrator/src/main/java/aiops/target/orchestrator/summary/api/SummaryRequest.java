package aiops.target.orchestrator.summary.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.UUID;

/** 계약 {@code SummarizeConversationRequest}. */
public record SummaryRequest(
        @JsonProperty("workspace_id") UUID workspaceId,
        @NotEmpty @Size(max = 100) List<@Valid Message> messages,
        @JsonProperty("max_output_tokens") Integer maxOutputTokens) {

    public record Message(
            @JsonProperty("role") String role,
            @JsonProperty("content") @Size(max = 8000) String content) {}
}
