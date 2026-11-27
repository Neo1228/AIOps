package aiops.target.usage.reservation.application;

import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.reservation.domain.ModelUsageRecorded;
import aiops.target.usage.reservation.domain.ProcessedEventRepository;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Objects;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.transaction.support.TransactionOperations;

/**
 * {@code ModelUsageRecorded} 소비 유스케이스: 예약 사용량 기록, 종료 예약의 쿼터 직접 가산 (ADR-0010).
 *
 * <p>트랜잭션 1개 = 처리 기록 INSERT(중복 판정) → 예약 조건부 갱신 → 쿼터 갱신. 갱신 순서는 확정·해제와 같은 예약 → 쿼터 순서 (교착 회피).
 */
public class ModelUsageService {

    private static final Logger log = LoggerFactory.getLogger(ModelUsageService.class);

    /** 같은 예약의 동시 갱신(확정·다른 이벤트) 충돌 시 재판정 최대 횟수. */
    private static final int MAX_ATTEMPTS = 3;

    private final ProcessedEventRepository processedEvents;
    private final QuotaReservationRepository reservations;
    private final TokenQuotaRepository tokenQuotas;
    private final TransactionOperations transactions;
    private final Clock clock;

    public ModelUsageService(
            ProcessedEventRepository processedEvents,
            QuotaReservationRepository reservations,
            TokenQuotaRepository tokenQuotas,
            TransactionOperations transactions,
            Clock clock) {
        this.processedEvents = Objects.requireNonNull(processedEvents, "processedEvents must not be null");
        this.reservations = Objects.requireNonNull(reservations, "reservations must not be null");
        this.tokenQuotas = Objects.requireNonNull(tokenQuotas, "tokenQuotas must not be null");
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    /**
     * 이벤트 사용량 반영. 같은 {@code event_id} 재전달은 변경 없이 {@link UsageRecordingResult#DUPLICATE_IGNORED}.
     *
     * <p>예외 시 트랜잭션 롤백 → 처리 기록 미저장, 재전달 시 재처리.
     *
     * @throws QuotaReservationNotFoundException 미등록 예약 (예약 밖 사용량 기록 대신 거절, ADR-0010)
     * @throws ModelUsageMismatchException 이벤트의 워크스페이스·Agent Run이 예약과 불일치
     * @throws IllegalStateException 동시 갱신 충돌이 재판정 횟수 안에 미해소
     */
    public UsageRecordingResult recordModelUsage(ModelUsageRecorded event) {
        Objects.requireNonNull(event, "event must not be null");
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            try {
                UsageRecordingResult result = transactions.execute(status -> tryRecord(event));
                logResult(event, Objects.requireNonNull(result, "transaction result must not be null"));
                return result;
            } catch (ConcurrentReservationUpdateException e) {
                // 롤백 완료: 처리 기록 포함 쓰기 없음, 재조회로 재판정
            }
        }
        throw new IllegalStateException(
                "event " + event.eventId() + " not resolved after " + MAX_ATTEMPTS + " attempts");
    }

    private UsageRecordingResult tryRecord(ModelUsageRecorded event) {
        Instant now = clock.instant().truncatedTo(ChronoUnit.MICROS);
        if (!processedEvents.add(event.eventId(), ModelUsageRecorded.EVENT_TYPE, event.reservationId(), now)) {
            return UsageRecordingResult.DUPLICATE_IGNORED;
        }
        QuotaReservation reservation = reservations
                .findById(event.reservationId())
                .orElseThrow(() -> new QuotaReservationNotFoundException(event.reservationId()));
        if (!reservation.workspaceId().equals(event.workspaceId())
                || !reservation.runId().equals(event.runId())) {
            throw new ModelUsageMismatchException(event.eventId(), event.reservationId());
        }
        TokenCount quotaCharge = reservation.recordUsage(event.totalTokens());
        if (!reservations.updateUsage(reservation)) {
            throw new ConcurrentReservationUpdateException();
        }
        if (reservation.status() == QuotaReservationStatus.RESERVED) {
            return UsageRecordingResult.RECORDED_TO_RESERVATION;
        }
        if (quotaCharge.value() > 0) {
            tokenQuotas.addUsedTokens(reservation.workspaceId(), quotaCharge, now);
        }
        return UsageRecordingResult.RECORDED_TO_QUOTA;
    }

    private static void logResult(ModelUsageRecorded event, UsageRecordingResult result) {
        log.atInfo()
                .setMessage("model usage event processed: event_id={} reservation_id={} result={} tokens={}")
                .addArgument(event.eventId())
                .addArgument(event.reservationId())
                .addArgument(result)
                .addArgument(event.totalTokens().value())
                .addKeyValue("event", "model_usage_event_processed")
                .addKeyValue("event_id", event.eventId())
                .addKeyValue("reservation_id", event.reservationId())
                .addKeyValue("workspace_id", event.workspaceId())
                .addKeyValue("run_id", event.runId())
                .addKeyValue("invocation_id", event.invocationId())
                .addKeyValue("result", result)
                .addKeyValue("input_tokens", event.inputTokens().value())
                .addKeyValue("output_tokens", event.outputTokens().value())
                .log();
    }

    /** 예약 조건부 갱신 0행: 트랜잭션 롤백용 신호. */
    private static final class ConcurrentReservationUpdateException extends RuntimeException {

        private static final long serialVersionUID = 1L;

        ConcurrentReservationUpdateException() {
            super(null, null, false, false);
        }
    }
}
