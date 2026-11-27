package aiops.target.usage.reservation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.UsageDatabaseTest;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.support.TransactionOperations;

@UsageDatabaseTest
class JdbcQuotaReservationRepositoryTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00.123456Z");
    private static final Duration TTL = Duration.ofMinutes(5);

    @Autowired
    JdbcQuotaReservationRepository repository;

    @Autowired
    JdbcClient jdbcClient;

    @Autowired
    TransactionOperations transactionOperations;

    TestWorkspaces workspaces;
    WorkspaceId workspace;

    @BeforeEach
    void setUp() {
        workspaces = new TestWorkspaces(jdbcClient);
        workspace = workspaces.create(1_000);
    }

    @AfterEach
    void tearDown() {
        workspaces.deleteAll();
    }

    private QuotaReservation newReservation(String key, Instant now) {
        return QuotaReservation.reserve(
                ReservationId.newId(),
                workspace,
                new AgentRunId(UUID.randomUUID()),
                new IdempotencyKey(key),
                TokenCount.of(100),
                now,
                TTL);
    }

    private static String uniqueKey() {
        return "it-" + UUID.randomUUID();
    }

    @Test
    void addStoresReservationAndCreationHistory() {
        QuotaReservation reservation = newReservation(uniqueKey(), NOW);

        assertThat(repository.add(reservation, "reserveQuota")).isTrue();

        QuotaReservation found = repository.findById(reservation.id()).orElseThrow();
        assertThat(found.status()).isEqualTo(QuotaReservationStatus.RESERVED);
        assertThat(found.workspaceId()).isEqualTo(workspace);
        assertThat(found.runId()).isEqualTo(reservation.runId());
        assertThat(found.reservedTokens()).isEqualTo(TokenCount.of(100));
        assertThat(found.createdAt()).isEqualTo(NOW);
        assertThat(found.expiresAt()).isEqualTo(NOW.plus(TTL));
        assertThat(found.closedAt()).isEmpty();
        assertThat(found.version()).isZero();
        assertThat(history(reservation.id()))
                .containsExactly(Map.of("to_status", "RESERVED", "reason", "reserveQuota"));
    }

    @Test
    void addReturnsFalseForDuplicateIdempotencyKey() {
        String key = uniqueKey();
        QuotaReservation first = newReservation(key, NOW);
        QuotaReservation second = newReservation(key, NOW);

        assertThat(repository.add(first, "reserveQuota")).isTrue();
        assertThat(repository.add(second, "reserveQuota")).isFalse();

        assertThat(repository.findById(second.id())).isEmpty();
        assertThat(repository.findByIdempotencyKey(new IdempotencyKey(key)))
                .get()
                .extracting(QuotaReservation::id)
                .isEqualTo(first.id());
    }

    @Test
    void updateAppliesTransitionOnceAndRecordsHistory() {
        QuotaReservation reservation = newReservation(uniqueKey(), NOW);
        repository.add(reservation, "reserveQuota");
        QuotaReservation loaded = repository.findById(reservation.id()).orElseThrow();
        loaded.capture(TokenCount.of(42), NOW.plusSeconds(2));

        assertThat(repository.update(loaded, QuotaReservationStatus.RESERVED, "captureReservation"))
                .isTrue();

        QuotaReservation captured = repository.findById(reservation.id()).orElseThrow();
        assertThat(captured.status()).isEqualTo(QuotaReservationStatus.CAPTURED);
        assertThat(captured.usedTokens()).isEqualTo(TokenCount.of(42));
        assertThat(captured.closedAt()).contains(NOW.plusSeconds(2));
        assertThat(captured.version()).isEqualTo(1);
        assertThat(history(reservation.id()))
                .containsExactly(
                        Map.of("to_status", "RESERVED", "reason", "reserveQuota"),
                        Map.of("from_status", "RESERVED", "to_status", "CAPTURED", "reason", "captureReservation"));
    }

    @Test
    void updateWithStaleVersionOrStatusChangesNothing() {
        QuotaReservation reservation = newReservation(uniqueKey(), NOW);
        repository.add(reservation, "reserveQuota");
        QuotaReservation first = repository.findById(reservation.id()).orElseThrow();
        QuotaReservation concurrent = repository.findById(reservation.id()).orElseThrow();
        first.release(NOW.plusSeconds(1));
        concurrent.capture(TokenCount.of(10), NOW.plusSeconds(1));

        assertThat(repository.update(first, QuotaReservationStatus.RESERVED, "releaseReservation"))
                .isTrue();
        assertThat(repository.update(concurrent, QuotaReservationStatus.RESERVED, "captureReservation"))
                .isFalse();

        assertThat(repository.findById(reservation.id()).orElseThrow().status())
                .isEqualTo(QuotaReservationStatus.RELEASED);
        assertThat(history(reservation.id())).hasSize(2);
    }

    @Test
    void listsOnlyReservedReservationsPastExpiry() {
        Instant past = NOW.minus(TTL).minusSeconds(10);
        QuotaReservation expired = newReservation(uniqueKey(), past);
        QuotaReservation alive = newReservation(uniqueKey(), NOW);
        QuotaReservation closed = newReservation(uniqueKey(), past);
        repository.add(expired, "reserveQuota");
        repository.add(alive, "reserveQuota");
        repository.add(closed, "reserveQuota");
        QuotaReservation closing = repository.findById(closed.id()).orElseThrow();
        closing.release(NOW);
        repository.update(closing, QuotaReservationStatus.RESERVED, "releaseReservation");

        List<ReservationId> ids = repository.listExpiredReservationIds(NOW, 1_000);

        assertThat(ids).contains(expired.id()).doesNotContain(alive.id(), closed.id());
    }

    @Test
    void concurrentTransactionsListDisjointExpiredReservations() throws Exception {
        Instant past = NOW.minus(Duration.ofDays(3650)); // 다른 잔여 행보다 앞선 만료 시각
        List<ReservationId> created = new ArrayList<>();
        for (int i = 0; i < 4; i++) {
            QuotaReservation reservation = newReservation(uniqueKey(), past.plusSeconds(i));
            repository.add(reservation, "reserveQuota");
            created.add(reservation.id());
        }
        CountDownLatch listed = new CountDownLatch(1);
        CountDownLatch finish = new CountDownLatch(1);
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try {
            Future<List<ReservationId>> first = executor.submit(() -> transactionOperations.execute(status -> {
                List<ReservationId> ids = repository.listExpiredReservationIds(NOW, 2);
                listed.countDown();
                awaitQuietly(finish); // 커밋 전까지 행 잠금 유지
                return ids;
            }));
            assertThat(listed.await(30, TimeUnit.SECONDS)).isTrue();

            List<ReservationId> second =
                    transactionOperations.execute(status -> repository.listExpiredReservationIds(NOW, 1_000));
            finish.countDown();
            List<ReservationId> locked = first.get(30, TimeUnit.SECONDS);

            assertThat(locked).hasSize(2).doesNotContainAnyElementsOf(second);
            List<ReservationId> union = new ArrayList<>(locked);
            union.addAll(second);
            assertThat(union).containsAll(created);
        } finally {
            finish.countDown();
            executor.shutdownNow();
            executor.awaitTermination(10, TimeUnit.SECONDS);
        }
    }

    private static void awaitQuietly(CountDownLatch latch) {
        try {
            if (!latch.await(30, TimeUnit.SECONDS)) {
                throw new AssertionError("lock holder not released within 30s");
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(e);
        }
    }

    @Test
    void statusColumnRejectsValuesOutsideStateMachine() {
        QuotaReservation reservation = newReservation(uniqueKey(), NOW);
        repository.add(reservation, "reserveQuota");

        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE quota_reservation SET status = 'DONE' WHERE reservation_id = :id")
                        .param("id", reservation.id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    @Test
    void closedAtMustAccompanyTerminalStatus() {
        QuotaReservation reservation = newReservation(uniqueKey(), NOW);
        repository.add(reservation, "reserveQuota");

        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE quota_reservation SET status = 'CAPTURED' WHERE reservation_id = :id")
                        .param("id", reservation.id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    @Test
    void timestampsRoundTripAtMicrosecondPrecision() {
        Instant now = Instant.parse("2026-11-27T10:00:00.123456789Z").truncatedTo(ChronoUnit.MICROS);
        QuotaReservation reservation = newReservation(uniqueKey(), now);
        repository.add(reservation, "reserveQuota");

        assertThat(repository.findById(reservation.id()).orElseThrow().createdAt())
                .isEqualTo(now);
    }

    /** 이력 행: null 아닌 열만 (from_status, to_status, reason), 발생 순. */
    private List<Map<String, String>> history(ReservationId id) {
        return jdbcClient
                .sql("""
                        SELECT from_status, to_status, reason
                        FROM quota_reservation_status_history
                        WHERE reservation_id = :id
                        ORDER BY id
                        """)
                .param("id", id.value())
                .query((rs, rowNum) -> {
                    Map<String, String> row = new java.util.LinkedHashMap<>();
                    for (String column : List.of("from_status", "to_status", "reason")) {
                        String value = rs.getString(column);
                        if (value != null) {
                            row.put(column, value);
                        }
                    }
                    return Map.copyOf(row);
                })
                .list();
    }

    @Test
    void updateUsageStoresUsageWithoutHistoryAndRejectsStaleVersion() {
        QuotaReservation reservation = newReservation(uniqueKey(), NOW);
        repository.add(reservation, "reserveQuota");
        QuotaReservation loaded = repository.findById(reservation.id()).orElseThrow();
        loaded.recordUsage(TokenCount.of(40));

        assertThat(repository.updateUsage(loaded)).isTrue();
        assertThat(repository.updateUsage(loaded)).isFalse(); // 같은 버전 재저장: 충돌

        QuotaReservation found = repository.findById(reservation.id()).orElseThrow();
        assertThat(found.recordedTokens()).isEqualTo(TokenCount.of(40));
        assertThat(found.usedTokens()).isEqualTo(TokenCount.of(40));
        assertThat(found.status()).isEqualTo(QuotaReservationStatus.RESERVED);
        assertThat(found.version()).isEqualTo(1);
        assertThat(jdbcClient
                        .sql("SELECT count(*) FROM quota_reservation_status_history WHERE reservation_id = :id")
                        .param("id", reservation.id().value())
                        .query(Long.class)
                        .single())
                .isEqualTo(1L);
    }
}
