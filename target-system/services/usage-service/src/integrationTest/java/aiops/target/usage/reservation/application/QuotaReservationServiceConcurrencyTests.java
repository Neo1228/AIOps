package aiops.target.usage.reservation.application;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.UsageDatabaseTest;
import aiops.target.usage.quota.domain.QuotaExceededException;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.ReservationId;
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
