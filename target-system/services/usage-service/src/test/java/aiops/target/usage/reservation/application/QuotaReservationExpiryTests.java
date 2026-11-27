package aiops.target.usage.reservation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.kernel.IllegalStatusTransitionException;
import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository.StatusChange;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class QuotaReservationExpiryTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00.123456Z");
    private static final Duration TTL = Duration.ofMinutes(5);
    private static final WorkspaceId WORKSPACE = new WorkspaceId(UUID.randomUUID());

    InMemoryQuotaReservationRepository reservations;
    InMemoryTokenQuotaRepository tokenQuotas;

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
    }

    private QuotaReservationService serviceAt(Instant instant) {
        return new QuotaReservationService(
                reservations,
                tokenQuotas,
                new InMemoryTransactions(reservations, tokenQuotas),
                Clock.fixed(instant, ZoneOffset.UTC),
                TTL);
    }

    private ReservationId reserve(Instant at, String key, long tokens) {
        return serviceAt(at)
                .reserveQuota(new ReserveQuotaCommand(
                        WORKSPACE, new AgentRunId(UUID.randomUUID()), TokenCount.of(tokens), new IdempotencyKey(key)));
    }

    private TokenQuota quota() {
        return tokenQuotas.findByWorkspaceId(WORKSPACE).orElseThrow();
    }

    private QuotaReservationStatus statusOf(ReservationId id) {
        return reservations.findById(id).orElseThrow().status();
    }

    @Test
    void expiresReservedReservationWhenExpiresAtEqualsNow() {
        ReservationId id = reserve(NOW, "k1", 400);

        List<QuotaReservation> expired = serviceAt(NOW.plus(TTL)).expireReservations(10);

        assertThat(expired).extracting(QuotaReservation::id).containsExactly(id);
        assertThat(statusOf(id)).isEqualTo(QuotaReservationStatus.EXPIRED);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(reservations.history())
                .contains(new StatusChange(
                        id, QuotaReservationStatus.RESERVED, QuotaReservationStatus.EXPIRED, "expireReservations"));
    }

    @Test
    void leavesReservationsNotYetExpired() {
        ReservationId id = reserve(NOW, "k1", 400);

        List<QuotaReservation> expired =
                serviceAt(NOW.plus(TTL).minusNanos(1_000)).expireReservations(10);

        assertThat(expired).isEmpty();
        assertThat(statusOf(id)).isEqualTo(QuotaReservationStatus.RESERVED);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.of(400));
    }

    @Test
    void leavesTerminalReservations() {
        ReservationId captured = reserve(NOW, "k1", 100);
        ReservationId released = reserve(NOW, "k2", 100);
        serviceAt(NOW).captureReservation(captured, TokenCount.of(40));
        serviceAt(NOW).releaseReservation(released);

        List<QuotaReservation> expired = serviceAt(NOW.plus(TTL)).expireReservations(10);

        assertThat(expired).isEmpty();
        assertThat(statusOf(captured)).isEqualTo(QuotaReservationStatus.CAPTURED);
        assertThat(statusOf(released)).isEqualTo(QuotaReservationStatus.RELEASED);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(40));
    }

    @Test
    void expiryChargesUsageRecordedFromEvents() {
        ReservationId id = reserve(NOW, "k1", 400);
        QuotaReservation reservation = reservations.findById(id).orElseThrow();
        reservation.recordUsage(TokenCount.of(35));
        reservations.updateUsage(reservation);

        serviceAt(NOW.plus(TTL)).expireReservations(10);

        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(35));
        assertThat(reservations.findById(id).orElseThrow().usedTokens()).isEqualTo(TokenCount.of(35));
    }

    @Test
    void respectsLimitInExpiresAtOrder() {
        ReservationId first = reserve(NOW, "k1", 100);
        ReservationId second = reserve(NOW.plusSeconds(1), "k2", 100);
        ReservationId third = reserve(NOW.plusSeconds(2), "k3", 100);
        QuotaReservationService later = serviceAt(NOW.plus(TTL).plusSeconds(10));

        List<QuotaReservation> firstBatch = later.expireReservations(2);
        List<QuotaReservation> secondBatch = later.expireReservations(2);

        assertThat(firstBatch).extracting(QuotaReservation::id).containsExactly(first, second);
        assertThat(secondBatch).extracting(QuotaReservation::id).containsExactly(third);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void rejectsNonPositiveLimit() {
        assertThatThrownBy(() -> serviceAt(NOW).expireReservations(0)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void captureAfterExpiryIsIllegalTransition() {
        ReservationId id = reserve(NOW, "k1", 400);
        QuotaReservationService later = serviceAt(NOW.plus(TTL));
        later.expireReservations(10);

        assertThatThrownBy(() -> later.captureReservation(id, TokenCount.of(10)))
                .isInstanceOf(IllegalStatusTransitionException.class);
        assertThatThrownBy(() -> later.releaseReservation(id)).isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
    }
}
