package aiops.target.usage.reservation.application;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.UsageDatabaseTest;
import aiops.target.usage.quota.domain.QuotaExceededException;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.support.TransactionOperations;

/** 같은 워크스페이스 동시 예약의 원자성: 실제 PostgreSQL 트랜잭션·행 잠금 대상. */
@UsageDatabaseTest
class QuotaReservationServiceConcurrencyTests {

    private static final int THREADS = 8;
    private static final int REQUESTS = 20;

    @Autowired
    QuotaReservationService service;

    @Autowired
    TokenQuotaRepository tokenQuotas;

    @Autowired
    JdbcClient jdbcClient;

    @Autowired
    QuotaReservationRepository reservations;

    @Autowired
    TransactionOperations transactionOperations;

    TestWorkspaces workspaces;
    ExecutorService executor;

    @BeforeEach
    void setUp() {
        workspaces = new TestWorkspaces(jdbcClient);
        executor = Executors.newFixedThreadPool(THREADS);
    }

    @AfterEach
    void tearDown() throws InterruptedException {
        executor.shutdownNow();
        executor.awaitTermination(10, TimeUnit.SECONDS);
        workspaces.deleteAll();
    }

    @Test
    void concurrentReservationsNeverExceedLimit() throws Exception {
        WorkspaceId workspace = workspaces.create(100);
        List<Callable<ReservationId>> tasks = new ArrayList<>();
        for (int i = 0; i < REQUESTS; i++) {
            tasks.add(() -> service.reserveQuota(new ReserveQuotaCommand(
                    workspace,
                    new AgentRunId(UUID.randomUUID()),
                    TokenCount.of(10),
                    new IdempotencyKey("it-" + UUID.randomUUID()))));
        }

        List<Future<ReservationId>> results = runTogether(tasks);

        int succeeded = 0;
        int rejected = 0;
        for (Future<ReservationId> result : results) {
            try {
                result.get();
                succeeded++;
            } catch (ExecutionException e) {
                assertThat(e.getCause()).isInstanceOf(QuotaExceededException.class);
                rejected++;
            }
        }
        TokenQuota quota = tokenQuotas.findByWorkspaceId(workspace).orElseThrow();
        assertThat(succeeded).isEqualTo(10);
        assertThat(rejected).isEqualTo(REQUESTS - 10);
        assertThat(quota.reservedTokens()).isEqualTo(TokenCount.of(100));
        assertThat(reservationCount(workspace)).isEqualTo(10);
    }

    @Test
    void concurrentRequestsWithSameIdempotencyKeyCreateOneReservation() throws Exception {
        WorkspaceId workspace = workspaces.create(1_000);
        ReserveQuotaCommand command = new ReserveQuotaCommand(
                workspace,
                new AgentRunId(UUID.randomUUID()),
                TokenCount.of(10),
                new IdempotencyKey("it-" + UUID.randomUUID()));
        List<Callable<ReservationId>> tasks = new ArrayList<>();
        for (int i = 0; i < REQUESTS; i++) {
            tasks.add(() -> service.reserveQuota(command));
        }

        Set<ReservationId> ids = new java.util.HashSet<>();
        for (Future<ReservationId> result : runTogether(tasks)) {
            ids.add(result.get());
        }

        assertThat(ids).hasSize(1);
        assertThat(reservationCount(workspace)).isEqualTo(1);
        assertThat(tokenQuotas.findByWorkspaceId(workspace).orElseThrow().reservedTokens())
                .isEqualTo(TokenCount.of(10));
    }

    @Test
    void concurrentExpirySweepsExpireEachReservationOnceAndRestoreQuota() throws Exception {
        WorkspaceId workspace = workspaces.create(1_000);
        List<ReservationId> ids = new ArrayList<>();
        for (int i = 0; i < 6; i++) {
            ids.add(service.reserveQuota(new ReserveQuotaCommand(
                    workspace,
                    new AgentRunId(UUID.randomUUID()),
                    TokenCount.of(50),
                    new IdempotencyKey("it-" + UUID.randomUUID()))));
        }
        QuotaReservation used = reservations.findById(ids.get(0)).orElseThrow();
        used.recordUsage(TokenCount.of(30));
        assertThat(reservations.updateUsage(used)).isTrue();
        QuotaReservationService sweeperService = new QuotaReservationService(
                reservations,
                tokenQuotas,
                transactionOperations,
                Clock.fixed(Instant.now().plus(Duration.ofHours(1)), ZoneOffset.UTC),
                Duration.ofMinutes(5));
        CountDownLatch start = new CountDownLatch(1);
        List<Future<List<QuotaReservation>>> sweeps = new ArrayList<>();
        for (int i = 0; i < 2; i++) {
            sweeps.add(executor.submit(() -> {
                start.await();
                return sweeperService.expireReservations(2);
            }));
        }
        start.countDown();
        List<ReservationId> expired = new ArrayList<>();
        for (Future<List<QuotaReservation>> sweep : sweeps) {
            sweep.get(30, TimeUnit.SECONDS).forEach(r -> expired.add(r.id()));
        }
        // 남은 만료 대상 정리 (다른 워크스페이스 잔여 행 포함 가능)
        List<QuotaReservation> batch;
        do {
            batch = sweeperService.expireReservations(100);
            batch.forEach(r -> expired.add(r.id()));
        } while (!batch.isEmpty());

        assertThat(expired).doesNotHaveDuplicates().containsAll(ids);
        for (ReservationId id : ids) {
            assertThat(reservations.findById(id).orElseThrow().status()).isEqualTo(QuotaReservationStatus.EXPIRED);
        }
        TokenQuota quota = tokenQuotas.findByWorkspaceId(workspace).orElseThrow();
        assertThat(quota.reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(quota.usedTokens()).isEqualTo(TokenCount.of(30));
    }

    private List<Future<ReservationId>> runTogether(List<Callable<ReservationId>> tasks) throws InterruptedException {
        CountDownLatch start = new CountDownLatch(1);
        List<Future<ReservationId>> futures = tasks.stream()
                .map(task -> executor.submit(() -> {
                    start.await();
                    return task.call();
                }))
                .collect(Collectors.toList());
        start.countDown();
        for (Future<ReservationId> future : futures) {
            try {
                future.get(30, TimeUnit.SECONDS);
            } catch (ExecutionException ignored) {
                // 결과 판정은 호출자 담당
            } catch (java.util.concurrent.TimeoutException e) {
                throw new AssertionError("reservation did not finish within 30s", e);
            }
        }
        return futures;
    }

    private long reservationCount(WorkspaceId workspace) {
        return jdbcClient
                .sql("SELECT count(*) FROM quota_reservation WHERE workspace_id = :workspaceId")
                .param("workspaceId", workspace.value())
                .query(Long.class)
                .single();
    }
}
