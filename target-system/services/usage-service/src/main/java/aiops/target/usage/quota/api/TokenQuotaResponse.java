package aiops.target.usage.quota.api;

import aiops.target.usage.quota.domain.TokenQuota;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.UUID;

/** 계약 {@code TokenQuota}. */
public record TokenQuotaResponse(
        @JsonProperty("workspace_id") UUID workspaceId,
        @JsonProperty("period_start") Instant periodStart,
        @JsonProperty("period_end") Instant periodEnd,
        @JsonProperty("limit_tokens") long limitTokens,
        @JsonProperty("used_tokens") long usedTokens,
        @JsonProperty("reserved_tokens") long reservedTokens,
        @JsonProperty("remaining_tokens") long remainingTokens) {

    static TokenQuotaResponse from(TokenQuota quota) {
        return new TokenQuotaResponse(
                quota.workspaceId().value(),
                quota.periodStart(),
                quota.periodEnd(),
                quota.limitTokens().value(),
                quota.usedTokens().value(),
                quota.reservedTokens().value(),
                quota.remainingTokens().value());
    }
}
