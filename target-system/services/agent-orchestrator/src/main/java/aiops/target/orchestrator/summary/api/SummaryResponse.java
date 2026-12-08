package aiops.target.orchestrator.summary.api;

import com.fasterxml.jackson.annotation.JsonProperty;

/** 계약 {@code ConversationSummaryResponse}. */
public record SummaryResponse(
        String summary,
        String model,
        @JsonProperty("input_tokens") long inputTokens,
        @JsonProperty("output_tokens") long outputTokens,
        @JsonProperty("prompt_version") int promptVersion) {}
