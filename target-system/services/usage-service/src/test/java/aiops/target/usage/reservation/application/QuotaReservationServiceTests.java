package aiops.target.usage.reservation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import aiops.target.shared.web.IllegalStatusTransitionException;
import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.QuotaExceededException;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.domain.WorkspaceNotFoundException;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository.StatusChange;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class QuotaReservationServiceTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00.123456789Z");
    private static final Instant NOW_MICROS = Instant.parse("2026-11-27T10:00:00.123456Z");
    private static final Duration TTL = Duration.ofMinutes(5);
    private static final WorkspaceId WORKSPACE = new WorkspaceId(UUID.randomUUID());

    InMemoryQuotaReservationRepository reservations;
    InMemoryTokenQuotaRepository tokenQuotas;
    QuotaReservationService service;

    @BeforeEach
    void setUp() {
        reservations = new InMemoryQuotaReservationRepository();
        tokenQuotas = new InMemoryTokenQuotaRepository();
        tokenQuotas.put(new TokenQuota(
                WORKSPACE,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(1_000),
                TokenCount.ZERO,
                TokenCount.ZERO));
        service = new QuotaReservationService(
                reservations,
                tokenQuotas,
                new InMemoryTransactions(reservations, tokenQuotas),
                Clock.fixed(NOW, ZoneOffset.UTC),
                TTL);
    }

    private static ReserveQuotaCommand command(String key, long tokens) {
        return command(key, new AgentRunId(UUID.randomUUID()), tokens);
    }

    private static ReserveQuotaCommand command(String key, AgentRunId runId, long tokens) {
        return new ReserveQuotaCommand(WORKSPACE, runId, TokenCount.of(tokens), new IdempotencyKey(key));
    }

    private TokenQuota quota() {
        return tokenQuotas.findByWorkspaceId(WORKSPACE).orElseThrow();
    }

    @Test
    void reserveCreatesReservedReservationAndHoldsTokens() {
        ReservationId id = service.reserveQuota(command("k1", 400));

        QuotaReservation reservation = service.getReservation(id);
        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.RESERVED);
        assertThat(reservation.createdAt()).isEqualTo(NOW_MICROS);
        assertThat(reservation.expiresAt()).isEqualTo(NOW_MICROS.plus(TTL));
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.of(400));
        assertThat(quota().remainingTokens()).isEqualTo(TokenCount.of(600));
        assertThat(reservations.history())
                .containsExactly(new StatusChange(id, null, QuotaReservationStatus.RESERVED, "reserveQuota"));
    }

    @Test
    void rejectsReservationWhenQuotaIsExhaustedWithoutLeavingReservation() {
        service.reserveQuota(command("k1", 900));

        assertThatThrownBy(() -> service.reserveQuota(command("k2", 101))).isInstanceOf(QuotaExceededException.class);

        assertThat(reservations.size()).isEqualTo(1);
        assertThat(reservations.findByIdempotencyKey(new IdempotencyKey("k2"))).isEmpty();
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.of(900));
    }

    @Test
    void rejectsReservationForUnknownWorkspace() {
        ReserveQuotaCommand unknown = new ReserveQuotaCommand(
                new WorkspaceId(UUID.randomUUID()),
                new AgentRunId(UUID.randomUUID()),
                TokenCount.of(1),
                new IdempotencyKey("k1"));

        assertThatThrownBy(() -> service.reserveQuota(unknown)).isInstanceOf(WorkspaceNotFoundException.class);
        assertThat(reservations.size()).isZero();
    }

    @Test
    void sameIdempotencyKeyAndBodyReturnsSameReservationWithoutHoldingMoreTokens() {
        AgentRunId run = new AgentRunId(UUID.randomUUID());
        ReservationId first = service.reserveQuota(command("k1", run, 300));

        ReservationId second = service.reserveQuota(command("k1", run, 300));

        assertThat(second).isEqualTo(first);
        assertThat(reservations.size()).isEqualTo(1);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.of(300));
    }

    @Test
    void sameIdempotencyKeyWithDifferentBodyIsRejected() {
        AgentRunId run = new AgentRunId(UUID.randomUUID());
        service.reserveQuota(command("k1", run, 300));

        assertThatThrownBy(() -> service.reserveQuota(command("k1", run, 301)))
                .isInstanceOf(IdempotencyKeyReusedException.class);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.of(300));
    }

    @Test
    void captureRecordsActualUsageAndReturnsUnusedTokens() {
        ReservationId id = service.reserveQuota(command("k1", 400));

        service.captureReservation(id, TokenCount.of(150));

        QuotaReservation reservation = service.getReservation(id);
        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.CAPTURED);
        assertThat(reservation.usedTokens()).isEqualTo(TokenCount.of(150));
        assertThat(reservation.closedAt()).contains(NOW_MICROS);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(150));
        assertThat(quota().remainingTokens()).isEqualTo(TokenCount.of(850));
        assertThat(reservations.history())
                .last()
                .isEqualTo(new StatusChange(
                        id, QuotaReservationStatus.RESERVED, QuotaReservationStatus.CAPTURED, "captureReservation"));
    }

    @Test
    void repeatedCaptureIsIdempotentAndDoesNotChargeTwice() {
        ReservationId id = service.reserveQuota(command("k1", 400));
        service.captureReservation(id, TokenCount.of(150));

        service.captureReservation(id, TokenCount.of(150));

        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(150));
        assertThat(reservations.history()).hasSize(2);
    }

    @Test
    void releaseReturnsAllReservedTokens() {
        ReservationId id = service.reserveQuota(command("k1", 400));

        service.releaseReservation(id);
        service.releaseReservation(id);

        assertThat(service.getReservation(id).status()).isEqualTo(QuotaReservationStatus.RELEASED);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(reservations.history()).hasSize(2);
    }

    @Test
    void captureAfterReleaseIsIllegalTransition() {
        ReservationId id = service.reserveQuota(command("k1", 400));
        service.releaseReservation(id);

        assertThatThrownBy(() -> service.captureReservation(id, TokenCount.of(10)))
                .isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void releaseAfterCaptureIsIllegalTransition() {
        ReservationId id = service.reserveQuota(command("k1", 400));
        service.captureReservation(id, TokenCount.of(10));

        assertThatThrownBy(() -> service.releaseReservation(id)).isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(10));
    }

    @Test
    void releaseChargesUsageRecordedFromEventsBeforeRelease() {
        ReservationId id = service.reserveQuota(command("k1", 400));
        QuotaReservation reservation = reservations.findById(id).orElseThrow();
        reservation.recordUsage(TokenCount.of(35));
        reservations.updateUsage(reservation);

        service.releaseReservation(id);

        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(35));
        assertThat(service.getReservation(id).usedTokens()).isEqualTo(TokenCount.of(35));
    }

    @Test
    void captureChargesRecordedUsageWhenReportedUsageIsLower() {
        ReservationId id = service.reserveQuota(command("k1", 400));
        QuotaReservation reservation = reservations.findById(id).orElseThrow();
        reservation.recordUsage(TokenCount.of(120));
        reservations.updateUsage(reservation);

        service.captureReservation(id, TokenCount.of(100));

        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(120));
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void unresolvedIdempotencyKeyContentionIsReportedAsInProgress() {
        QuotaReservationRepository contended = new QuotaReservationRepository() {
            @Override
            public Optional<QuotaReservation> findById(ReservationId id) {
                return Optional.empty();
            }

            @Override
            public Optional<QuotaReservation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
                return Optional.empty(); // 다른 요청의 예약이 아직 커밋 전
            }

            @Override
            public boolean add(QuotaReservation reservation, String reason) {
                return false; // unique 인덱스 대기 후 충돌
            }

            @Override
            public boolean update(QuotaReservation reservation, QuotaReservationStatus expectedStatus, String reason) {
                return false;
            }

            @Override
            public boolean updateUsage(QuotaReservation reservation) {
                return false;
            }

            @Override
            public List<ReservationId> listExpiredReservationIds(Instant now, int limit) {
                return List.of();
            }
        };
        QuotaReservationService contendedService = new QuotaReservationService(
                contended, tokenQuotas, new InMemoryTransactions(tokenQuotas), Clock.fixed(NOW, ZoneOffset.UTC), TTL);

        assertThatThrownBy(() -> contendedService.reserveQuota(command("k1", 1)))
                .isInstanceOf(IdempotencyRequestInProgressException.class);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void unknownReservationIsNotFound() {
        ReservationId unknown = ReservationId.newId();

        assertThatThrownBy(() -> service.captureReservation(unknown, TokenCount.of(1)))
                .isInstanceOf(QuotaReservationNotFoundException.class);
        assertThatThrownBy(() -> service.releaseReservation(unknown))
                .isInstanceOf(QuotaReservationNotFoundException.class);
        assertThatThrownBy(() -> service.getReservation(unknown)).isInstanceOf(QuotaReservationNotFoundException.class);
    }
}
