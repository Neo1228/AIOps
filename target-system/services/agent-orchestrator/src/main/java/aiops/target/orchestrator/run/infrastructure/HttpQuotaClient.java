package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.shared.web.HeaderNames;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.net.URI;
import java.time.Duration;
import java.util.Map;
import java.util.UUID;
import java.util.function.Supplier;

/** usage-service 쿼터 예약 HTTP 클라이언트 (계약 contracts/http/usage-service.openapi.yaml). */
public final class HttpQuotaClient implements QuotaClient {

    private final DownstreamHttpClient http;

    public HttpQuotaClient(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this(baseUrl, connectTimeout, () -> readTimeout);
    }

    public HttpQuotaClient(URI baseUrl, Duration connectTimeout, Supplier<Duration> readTimeout) {
        this.http = new DownstreamHttpClient(Downstream.USAGE_SERVICE, baseUrl, connectTimeout, readTimeout);
    }

    /** 적용 중인 read timeout. */
    public Duration readTimeout() {
        return http.readTimeout();
    }

    @Override
    public ReservationId reserveQuota(
            WorkspaceId workspaceId,
            AgentRunId runId,
            long requestedTokens,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout) {
        ReservationResponse response = http.post(
                "/v1/quota-reservations",
                new ReserveQuotaBody(workspaceId.value(), runId.value(), requestedTokens),
                Map.of(HeaderNames.IDEMPOTENCY_KEY, idempotencyKey),
                context,
                timeout,
                ReservationResponse.class);
        if (response.reservationId() == null) {
            throw new DownstreamFailedException(
                    Downstream.USAGE_SERVICE,
                    DownstreamFailure.ERROR_RESPONSE,
                    "upstream response misses reservation_id");
        }
        return new ReservationId(response.reservationId());
    }

    @Override
    public void captureReservation(ReservationId reservationId, TokenUsage usage, PropagationContext context) {
        http.post(
                "/v1/quota-reservations/" + reservationId + "/capture",
                new CaptureBody(usage.inputTokens(), usage.outputTokens()),
                Map.of(),
                context,
                http.readTimeout(),
                ReservationResponse.class);
    }

    @Override
    public void releaseReservation(ReservationId reservationId, PropagationContext context) {
        http.post(
                "/v1/quota-reservations/" + reservationId + "/release",
                null,
                Map.of(),
                context,
                http.readTimeout(),
                ReservationResponse.class);
    }

    record ReserveQuotaBody(
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("run_id") UUID runId,
            @JsonProperty("requested_tokens") long requestedTokens) {}

    record CaptureBody(
            @JsonProperty("input_tokens") long inputTokens,
            @JsonProperty("output_tokens") long outputTokens) {}

    record ReservationResponse(
            @JsonProperty("reservation_id") UUID reservationId,
            @JsonProperty("status") String status) {}
}
