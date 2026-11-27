package aiops.target.usage.reservation.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.kernel.IllegalStatusTransitionException;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.time.Duration;
import java.time.Instant;
import java.util.UUID;
import java.util.function.Consumer;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

class QuotaReservationTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final Duration TTL = Duration.ofMinutes(5);
    private static final WorkspaceId WORKSPACE = new WorkspaceId(UUID.randomUUID());
    private static final AgentRunId RUN = new AgentRunId(UUID.randomUUID());

    private static QuotaReservation newReservation() {
        return QuotaReservation.reserve(
                ReservationId.newId(), WORKSPACE, RUN, new IdempotencyKey("key-1"), TokenCount.of(100), NOW, TTL);
    }

    @Test
    void reserveStartsInReservedWithExpiryAfterTtl() {
        QuotaReservation reservation = newReservation();

        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.RESERVED);
        assertThat(reservation.reservedTokens()).isEqualTo(TokenCount.of(100));
        assertThat(reservation.usedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(reservation.expiresAt()).isEqualTo(NOW.plus(TTL));
        assertThat(reservation.closedAt()).isEmpty();
        assertThat(reservation.version()).isZero();
    }

    @Test
    void rejectsZeroRequestedTokens() {
        assertThatThrownBy(() -> QuotaReservation.reserve(
                        ReservationId.newId(), WORKSPACE, RUN, new IdempotencyKey("key-1"), TokenCount.ZERO, NOW, TTL))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void captureRecordsActualUsageAndClosesReservation() {
        QuotaReservation reservation = newReservation();
        Instant later = NOW.plusSeconds(3);

        reservation.capture(TokenCount.of(42), later);

        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.CAPTURED);
        assertThat(reservation.usedTokens()).isEqualTo(TokenCount.of(42));
        assertThat(reservation.closedAt()).contains(later);
    }

    @Test
    void captureIsAllowedAfterExpiryTimeUntilSweeperExpiresIt() {
        QuotaReservation reservation = newReservation();

        reservation.capture(TokenCount.of(1), NOW.plus(TTL).plusSeconds(1));

        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.CAPTURED);
    }

    @Test
    void releaseClosesReservationWithoutUsage() {
        QuotaReservation reservation = newReservation();

        reservation.release(NOW.plusSeconds(1));

        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.RELEASED);
        assertThat(reservation.usedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(reservation.closedAt()).contains(NOW.plusSeconds(1));
    }

    @Test
    void expireClosesReservationOnceExpiryTimeIsReached() {
        QuotaReservation reservation = newReservation();

        reservation.expire(NOW.plus(TTL));

        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.EXPIRED);
        assertThat(reservation.closedAt()).contains(NOW.plus(TTL));
    }

    @Test
    void rejectsExpiryBeforeExpiryTime() {
        QuotaReservation reservation = newReservation();

        assertThatThrownBy(() -> reservation.expire(NOW.plus(TTL).minusMillis(1)))
                .isInstanceOf(IllegalStateException.class);
        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.RESERVED);
    }

    static Stream<Arguments> closingActions() {
        Instant afterExpiry = NOW.plus(TTL).plusSeconds(1);
        return Stream.of(
                Arguments.of("capture", (Consumer<QuotaReservation>) r -> r.capture(TokenCount.of(1), afterExpiry)),
                Arguments.of("release", (Consumer<QuotaReservation>) r -> r.release(afterExpiry)),
                Arguments.of("expire", (Consumer<QuotaReservation>) r -> r.expire(afterExpiry)));
    }

    /** 종료 상태(CAPTURED, RELEASED, EXPIRED)에서는 모든 전이 거절. */
    @ParameterizedTest(name = "{0} after {2}")
    @MethodSource("closedReservationTransitions")
    void rejectsEveryTransitionFromTerminalStatus(
            String action, Consumer<QuotaReservation> transition, String closedBy, Consumer<QuotaReservation> close) {
        QuotaReservation reservation = newReservation();
        close.accept(reservation);
        QuotaReservationStatus closedStatus = reservation.status();

        assertThatThrownBy(() -> transition.accept(reservation))
                .isInstanceOf(IllegalStatusTransitionException.class)
                .satisfies(e -> assertThat(((IllegalStatusTransitionException) e).entityId())
                        .contains(reservation.id().toString()));
        assertThat(reservation.status()).isEqualTo(closedStatus);
    }

    static Stream<Arguments> closedReservationTransitions() {
        return closingActions()
                .flatMap(closing -> closingActions()
                        .map(transition -> Arguments.of(
                                transition.get()[0], transition.get()[1], closing.get()[0], closing.get()[1])));
    }

    @Test
    void matchesRequestOnlyForSameWorkspaceRunAndTokens() {
        QuotaReservation reservation = newReservation();

        assertThat(reservation.matchesRequest(WORKSPACE, RUN, TokenCount.of(100)))
                .isTrue();
        assertThat(reservation.matchesRequest(WORKSPACE, RUN, TokenCount.of(101)))
                .isFalse();
        assertThat(reservation.matchesRequest(WORKSPACE, new AgentRunId(UUID.randomUUID()), TokenCount.of(100)))
                .isFalse();
        assertThat(reservation.matchesRequest(new WorkspaceId(UUID.randomUUID()), RUN, TokenCount.of(100)))
                .isFalse();
    }

    @Test
    void restoreRejectsClosedAtInconsistentWithStatus() {
        assertThatThrownBy(() -> QuotaReservation.restore(
                        ReservationId.newId(),
                        WORKSPACE,
                        RUN,
                        new IdempotencyKey("key-1"),
                        QuotaReservationStatus.CAPTURED,
                        TokenCount.of(10),
                        TokenCount.of(5),
                        TokenCount.ZERO,
                        NOW.plus(TTL),
                        NOW,
                        null,
                        1))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void recordUsageWhileReservedAddsToReservationOnlyWithoutQuotaCharge() {
        QuotaReservation reservation = newReservation();

        TokenCount charge = reservation.recordUsage(TokenCount.of(30));
        reservation.recordUsage(TokenCount.of(150));

        assertThat(charge).isEqualTo(TokenCount.ZERO);
        assertThat(reservation.recordedTokens()).isEqualTo(TokenCount.of(180));
        assertThat(reservation.usedTokens()).isEqualTo(TokenCount.of(180));
        assertThat(reservation.status()).isEqualTo(QuotaReservationStatus.RESERVED);
    }

    @Test
    void captureUsesLargerOfReportedAndRecordedUsage() {
        QuotaReservation lower = newReservation();
        lower.recordUsage(TokenCount.of(60));
        lower.capture(TokenCount.of(40), NOW);

        QuotaReservation higher = newReservation();
        higher.recordUsage(TokenCount.of(60));
        higher.capture(TokenCount.of(75), NOW);

        assertThat(lower.usedTokens()).isEqualTo(TokenCount.of(60));
        assertThat(higher.usedTokens()).isEqualTo(TokenCount.of(75));
    }

    @Test
    void recordUsageAfterCaptureChargesOnlyExcessOverReportedUsage() {
        QuotaReservation reservation = newReservation();
        reservation.capture(TokenCount.of(50), NOW);

        TokenCount withinReported = reservation.recordUsage(TokenCount.of(30));
        TokenCount beyondReported = reservation.recordUsage(TokenCount.of(30));

        assertThat(withinReported).isEqualTo(TokenCount.ZERO);
        assertThat(beyondReported).isEqualTo(TokenCount.of(10));
        assertThat(reservation.recordedTokens()).isEqualTo(TokenCount.of(60));
        assertThat(reservation.usedTokens()).isEqualTo(TokenCount.of(60));
    }

    @Test
    void recordUsageAfterReleaseOrExpiryChargesFullTokens() {
        QuotaReservation released = newReservation();
        released.release(NOW);
        QuotaReservation expired = newReservation();
        expired.expire(NOW.plus(TTL));

        assertThat(released.recordUsage(TokenCount.of(25))).isEqualTo(TokenCount.of(25));
        assertThat(expired.recordUsage(TokenCount.of(7))).isEqualTo(TokenCount.of(7));
        assertThat(released.usedTokens()).isEqualTo(TokenCount.of(25));
        assertThat(released.status()).isEqualTo(QuotaReservationStatus.RELEASED);
    }

    @Test
    void restoreRejectsUsedTokensBelowRecordedTokens() {
        assertThatThrownBy(() -> QuotaReservation.restore(
                        ReservationId.newId(),
                        WORKSPACE,
                        RUN,
                        new IdempotencyKey("key-1"),
                        QuotaReservationStatus.RESERVED,
                        TokenCount.of(10),
                        TokenCount.of(4),
                        TokenCount.of(5),
                        NOW.plus(TTL),
                        NOW,
                        null,
                        0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
