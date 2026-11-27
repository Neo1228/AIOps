package aiops.target.usage.reservation.api;

import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.UUID;

/** 계약 {@code QuotaReservation}. {@code closed_at}은 RESERVED 동안 null. */
public record QuotaReservationResponse(
        @JsonProperty("reservation_id") UUID reservationId,
        @JsonProperty("workspace_id") UUID workspaceId,
        @JsonProperty("run_id") UUID runId,
        @JsonProperty("status") QuotaReservationStatus status,
        @JsonProperty("reserved_tokens") long reservedTokens,
        @JsonProperty("used_tokens") long usedTokens,
        @JsonProperty("expires_at") Instant expiresAt,
        @JsonProperty("created_at") Instant createdAt,
        @JsonProperty("closed_at") Instant closedAt) {

    static QuotaReservationResponse from(QuotaReservation reservation) {
        return new QuotaReservationResponse(
                reservation.id().value(),
                reservation.workspaceId().value(),
                reservation.runId().value(),
                reservation.status(),
                reservation.reservedTokens().value(),
                reservation.usedTokens().value(),
                reservation.expiresAt(),
                reservation.createdAt(),
                reservation.closedAt().orElse(null));
    }
}
