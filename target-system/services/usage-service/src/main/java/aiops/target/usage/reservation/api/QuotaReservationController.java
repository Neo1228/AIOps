package aiops.target.usage.reservation.api;

import aiops.target.shared.web.StandardHeaders;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.application.QuotaReservationService;
import aiops.target.usage.reservation.application.ReserveQuotaCommand;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.ReservationId;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/usage-service.openapi.yaml {@code quota-reservations}. */
@RestController
@RequestMapping("/v1/quota-reservations")
public class QuotaReservationController {

    private final QuotaReservationService service;

    public QuotaReservationController(QuotaReservationService service) {
        this.service = service;
    }

    /** operationId {@code reserveQuota}. 같은 멱등 키·같은 본문 재요청은 같은 201 응답. */
    @PostMapping
    public ResponseEntity<QuotaReservationResponse> reserveQuota(
            @RequestHeader(StandardHeaders.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @Valid @RequestBody ReserveQuotaRequest request) {
        ReservationId id = service.reserveQuota(new ReserveQuotaCommand(
                new WorkspaceId(request.workspaceId()),
                new AgentRunId(request.runId()),
                TokenCount.of(request.requestedTokens()),
                new IdempotencyKey(idempotencyKey)));
        return ResponseEntity.created(URI.create("/v1/quota-reservations/" + id))
                .body(QuotaReservationResponse.from(service.getReservation(id)));
    }

    /** operationId {@code captureReservation}. 실제 사용량 = input_tokens + output_tokens. */
    @PostMapping("/{reservation_id}/capture")
    public QuotaReservationResponse captureReservation(
            @PathVariable("reservation_id") UUID reservationId, @Valid @RequestBody CaptureReservationRequest request) {
        ReservationId id = new ReservationId(reservationId);
        TokenCount actualTokens = TokenCount.of(request.inputTokens()).plus(TokenCount.of(request.outputTokens()));
        service.captureReservation(id, actualTokens);
        return QuotaReservationResponse.from(service.getReservation(id));
    }

    /** operationId {@code releaseReservation}. */
    @PostMapping("/{reservation_id}/release")
    public QuotaReservationResponse releaseReservation(@PathVariable("reservation_id") UUID reservationId) {
        ReservationId id = new ReservationId(reservationId);
        service.releaseReservation(id);
        return QuotaReservationResponse.from(service.getReservation(id));
    }
}
