package aiops.target.usage.reservation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.EventId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.ModelInvocationId;
import aiops.target.usage.reservation.domain.ModelUsageRecorded;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import aiops.target.usage.reservation.infrastructure.InMemoryProcessedEventRepository;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class ModelUsageServiceTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final Clock CLOCK = Clock.fixed(NOW, ZoneOffset.UTC);
    private static final WorkspaceId WORKSPACE = new WorkspaceId(UUID.randomUUID());

    InMemoryProcessedEventRepository processedEvents;
    InMemoryQuotaReservationRepository reservations;
    InMemoryTokenQuotaRepository tokenQuotas;
    QuotaReservationService reservationService;
    ModelUsageService service;

    @BeforeEach
    void setUp() {
        processedEvents = new InMemoryProcessedEventRepository();
        reservations = new InMemoryQuotaReservationRepository();
        tokenQuotas = new InMemoryTokenQuotaRepository();
        tokenQuotas.put(new TokenQuota(
                WORKSPACE,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(1_000),
                TokenCount.ZERO,
                TokenCount.ZERO));
        InMemoryTransactions transactions = new InMemoryTransactions(processedEvents, reservations, tokenQuotas);
        reservationService =
                new QuotaReservationService(reservations, tokenQuotas, transactions, CLOCK, Duration.ofMinutes(5));
        service = new ModelUsageService(processedEvents, reservations, tokenQuotas, transactions, CLOCK);
    }

    private QuotaReservation reserve(long tokens) {
        ReservationId id = reservationService.reserveQuota(new ReserveQuotaCommand(
                WORKSPACE,
                new AgentRunId(UUID.randomUUID()),
                TokenCount.of(tokens),
                new IdempotencyKey("key-" + UUID.randomUUID())));
        return reservationService.getReservation(id);
    }

    private static ModelUsageRecorded event(QuotaReservation reservation, long input, long output) {
        return new ModelUsageRecorded(
                new EventId(UUID.randomUUID()),
                NOW,
                new ModelInvocationId(UUID.randomUUID()),
                reservation.runId(),
                reservation.id(),
                reservation.workspaceId(),
                TokenCount.of(input),
                TokenCount.of(output));
    }

    private TokenQuota quota() {
        return tokenQuotas.findByWorkspaceId(WORKSPACE).orElseThrow();
    }

    @Test
    void eventForReservedReservationAddsInputAndOutputToReservationOnly() {
        QuotaReservation reservation = reserve(400);
        ModelUsageRecorded event = event(reservation, 120, 45);

        assertThat(service.recordModelUsage(event)).isEqualTo(UsageRecordingResult.RECORDED_TO_RESERVATION);

        QuotaReservation stored = reservationService.getReservation(reservation.id());
        assertThat(stored.recordedTokens()).isEqualTo(TokenCount.of(165));
        assertThat(stored.usedTokens()).isEqualTo(TokenCount.of(165));
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.of(400));
        assertThat(processedEvents.find(event.eventId())).contains(reservation.id());
    }

    @Test
    void duplicateDeliveryIsIgnoredWithoutDoubleCounting() {
        QuotaReservation reservation = reserve(400);
        ModelUsageRecorded event = event(reservation, 100, 0);

        service.recordModelUsage(event);
        UsageRecordingResult second = service.recordModelUsage(event);

        assertThat(second).isEqualTo(UsageRecordingResult.DUPLICATE_IGNORED);
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.of(100));
        assertThat(processedEvents.size()).isEqualTo(1);
    }

    @Test
    void lateEventAfterCaptureChargesOnlyUsageBeyondCapturedTotal() {
        QuotaReservation reservation = reserve(400);
        service.recordModelUsage(event(reservation, 50, 10));
        reservationService.captureReservation(reservation.id(), TokenCount.of(100));

        UsageRecordingResult covered = service.recordModelUsage(event(reservation, 30, 10));
        UsageRecordingResult beyond = service.recordModelUsage(event(reservation, 20, 5));

        assertThat(covered).isEqualTo(UsageRecordingResult.RECORDED_TO_QUOTA);
        assertThat(beyond).isEqualTo(UsageRecordingResult.RECORDED_TO_QUOTA);
        QuotaReservation stored = reservationService.getReservation(reservation.id());
        assertThat(stored.status()).isEqualTo(QuotaReservationStatus.CAPTURED);
        assertThat(stored.recordedTokens()).isEqualTo(TokenCount.of(125));
        assertThat(stored.usedTokens()).isEqualTo(TokenCount.of(125));
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(125));
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void lateEventAfterReleaseChargesQuotaDirectly() {
        QuotaReservation reservation = reserve(400);
        reservationService.releaseReservation(reservation.id());

        UsageRecordingResult result = service.recordModelUsage(event(reservation, 70, 8));

        assertThat(result).isEqualTo(UsageRecordingResult.RECORDED_TO_QUOTA);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(78));
        assertThat(reservationService.getReservation(reservation.id()).status())
                .isEqualTo(QuotaReservationStatus.RELEASED);
    }

    @Test
    void unknownReservationIsRejectedAndEventStaysUnprocessed() {
        QuotaReservation known = reserve(400);
        ModelUsageRecorded unknown = new ModelUsageRecorded(
                new EventId(UUID.randomUUID()),
                NOW,
                new ModelInvocationId(UUID.randomUUID()),
                known.runId(),
                ReservationId.newId(),
                WORKSPACE,
                TokenCount.of(10),
                TokenCount.of(1));

        assertThatThrownBy(() -> service.recordModelUsage(unknown))
                .isInstanceOf(QuotaReservationNotFoundException.class);
        assertThat(processedEvents.find(unknown.eventId())).isEmpty();
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void eventWithDifferentRunIsRejected() {
        QuotaReservation reservation = reserve(400);
        ModelUsageRecorded otherRun = new ModelUsageRecorded(
                new EventId(UUID.randomUUID()),
                NOW,
                new ModelInvocationId(UUID.randomUUID()),
                new AgentRunId(UUID.randomUUID()),
                reservation.id(),
                WORKSPACE,
                TokenCount.of(10),
                TokenCount.of(1));

        assertThatThrownBy(() -> service.recordModelUsage(otherRun)).isInstanceOf(ModelUsageMismatchException.class);
        assertThat(processedEvents.size()).isZero();
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.ZERO);
    }

    @Test
    void storageFailureRollsBackWithoutProcessedRecord() {
        QuotaReservation reservation = reserve(400);
        processedEvents.failNextAdd(new IllegalStateException("database unavailable"));
        ModelUsageRecorded event = event(reservation, 10, 1);

        assertThatThrownBy(() -> service.recordModelUsage(event)).isInstanceOf(IllegalStateException.class);
        assertThat(service.recordModelUsage(event)).isEqualTo(UsageRecordingResult.RECORDED_TO_RESERVATION);
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.of(11));
    }

    @Test
    void concurrentReservationUpdateIsRetriedWithFreshState() {
        QuotaReservation reservation = reserve(400);
        AtomicInteger reads = new AtomicInteger();
        QuotaReservationRepository contended = new QuotaReservationRepository() {
            @Override
            public Optional<QuotaReservation> findById(ReservationId id) {
                Optional<QuotaReservation> found = reservations.findById(id);
                if (reads.incrementAndGet() == 1) {
                    reservations.bumpVersion(id); // 조회 직후 다른 트랜잭션의 선행 커밋
                }
                return found;
            }

            @Override
            public Optional<QuotaReservation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
                return reservations.findByIdempotencyKey(idempotencyKey);
            }

            @Override
            public boolean add(QuotaReservation r, String reason) {
                return reservations.add(r, reason);
            }

            @Override
            public boolean update(QuotaReservation r, QuotaReservationStatus expectedStatus, String reason) {
                return reservations.update(r, expectedStatus, reason);
            }

            @Override
            public boolean updateUsage(QuotaReservation r) {
                return reservations.updateUsage(r);
            }

            @Override
            public List<ReservationId> listExpiredReservationIds(Instant now, int limit) {
                return reservations.listExpiredReservationIds(now, limit);
            }
        };
        ModelUsageService contendedService = new ModelUsageService(
                processedEvents, contended, tokenQuotas, new InMemoryTransactions(processedEvents, tokenQuotas), CLOCK);

        UsageRecordingResult result = contendedService.recordModelUsage(event(reservation, 5, 5));

        assertThat(result).isEqualTo(UsageRecordingResult.RECORDED_TO_RESERVATION);
        assertThat(reads).hasValue(2);
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.of(10));
        assertThat(processedEvents.size()).isEqualTo(1);
    }
}
