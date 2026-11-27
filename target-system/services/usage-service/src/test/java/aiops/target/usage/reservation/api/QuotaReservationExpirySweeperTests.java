package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.application.QuotaReservationService;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.ReservationId;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class QuotaReservationExpirySweeperTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();

    private double expiredCount() {
        return meterRegistry
                .get(QuotaReservationExpirySweeper.EXPIRED_RESERVATIONS)
                .counter()
                .count();
    }

    @Test
    void countsExpiredReservationsAndStopsAfterPartialBatch() {
        RecordingQuotaReservationService service = new RecordingQuotaReservationService(3, 3, 1, 3);
        QuotaReservationExpirySweeper sweeper = new QuotaReservationExpirySweeper(service, 3, meterRegistry);

        sweeper.sweep();

        assertThat(service.limits).containsExactly(3, 3, 3);
        assertThat(expiredCount()).isEqualTo(7.0);
    }

    @Test
    void stopsWhenNothingExpired() {
        RecordingQuotaReservationService service = new RecordingQuotaReservationService(0);
        QuotaReservationExpirySweeper sweeper = new QuotaReservationExpirySweeper(service, 5, meterRegistry);

        sweeper.sweep();

        assertThat(service.limits).containsExactly(5);
        assertThat(expiredCount()).isZero();
    }

    @Test
    void boundsBatchesPerSweep() {
        RecordingQuotaReservationService service = new RecordingQuotaReservationService();
        service.alwaysFull = 2;
        QuotaReservationExpirySweeper sweeper = new QuotaReservationExpirySweeper(service, 2, meterRegistry);

        sweeper.sweep();

        assertThat(service.limits).hasSize(QuotaReservationExpirySweeper.MAX_BATCHES_PER_SWEEP);
        assertThat(expiredCount()).isEqualTo(2.0 * QuotaReservationExpirySweeper.MAX_BATCHES_PER_SWEEP);
    }

    @Test
    void swallowsServiceFailureAndKeepsCountOfCompletedBatches() {
        RecordingQuotaReservationService service = new RecordingQuotaReservationService(2);
        service.failAfterScripted = true;
        QuotaReservationExpirySweeper sweeper = new QuotaReservationExpirySweeper(service, 2, meterRegistry);

        assertThatCode(sweeper::sweep).doesNotThrowAnyException();

        assertThat(service.limits).hasSize(2);
        assertThat(expiredCount()).isEqualTo(2.0);
    }

    /** 배치별 만료 건수를 미리 정한 서비스 대역. */
    private static final class RecordingQuotaReservationService extends QuotaReservationService {

        private final Deque<Integer> scripted = new ArrayDeque<>();
        private final List<Integer> limits = new ArrayList<>();
        private int alwaysFull = -1;
        private boolean failAfterScripted;

        RecordingQuotaReservationService(Integer... batches) {
            this(new InMemoryQuotaReservationRepository(), new InMemoryTokenQuotaRepository());
            Collections.addAll(scripted, batches);
        }

        private RecordingQuotaReservationService(
                InMemoryQuotaReservationRepository reservations, InMemoryTokenQuotaRepository tokenQuotas) {
            super(
                    reservations,
                    tokenQuotas,
                    new InMemoryTransactions(reservations, tokenQuotas),
                    Clock.fixed(NOW, ZoneOffset.UTC),
                    Duration.ofMinutes(5));
        }

        @Override
        public List<QuotaReservation> expireReservations(int limit) {
            limits.add(limit);
            if (alwaysFull >= 0) {
                return reservations(alwaysFull);
            }
            if (scripted.isEmpty()) {
                if (failAfterScripted) {
                    throw new IllegalStateException("database unavailable");
                }
                return List.of();
            }
            return reservations(scripted.pop());
        }

        private static List<QuotaReservation> reservations(int count) {
            List<QuotaReservation> result = new ArrayList<>();
            for (int i = 0; i < count; i++) {
                result.add(QuotaReservation.reserve(
                        ReservationId.newId(),
                        new WorkspaceId(UUID.randomUUID()),
                        new AgentRunId(UUID.randomUUID()),
                        new IdempotencyKey("k" + i),
                        TokenCount.of(1),
                        NOW,
                        Duration.ofMinutes(5)));
            }
            return result;
        }
    }
}
