package aiops.target.usage.reservation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.UsageDatabaseTest;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.EventId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.ModelInvocationId;
import aiops.target.usage.reservation.domain.ModelUsageRecorded;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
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
import org.springframework.jdbc.core.simple.JdbcClient;

/** usage DB 대상 이벤트 사용량 반영: 처리 기록·예약·쿼터의 단일 트랜잭션, 중복 전달 차단. */
@UsageDatabaseTest
class ModelUsageServiceIntegrationTests {

    @Autowired
    ModelUsageService service;

    @Autowired
    QuotaReservationService reservationService;

    @Autowired
    TokenQuotaRepository tokenQuotas;

    @Autowired
    JdbcClient jdbcClient;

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

    private QuotaReservation reserve(long tokens) {
        ReservationId id = reservationService.reserveQuota(new ReserveQuotaCommand(
                workspace,
                new AgentRunId(UUID.randomUUID()),
                TokenCount.of(tokens),
                new IdempotencyKey("it-" + UUID.randomUUID())));
        return reservationService.getReservation(id);
    }

    private static ModelUsageRecorded event(
            QuotaReservation reservation, ReservationId target, long input, long output) {
        return new ModelUsageRecorded(
                new EventId(UUID.randomUUID()),
                Instant.parse("2026-11-27T10:00:00Z"),
                new ModelInvocationId(UUID.randomUUID()),
                reservation.runId(),
                target,
                reservation.workspaceId(),
                TokenCount.of(input),
                TokenCount.of(output));
    }

    private TokenQuota quota() {
        return tokenQuotas.findByWorkspaceId(workspace).orElseThrow();
    }

    private long processedCount(EventId eventId) {
        return jdbcClient
                .sql("SELECT count(*) FROM processed_event WHERE event_id = :eventId")
                .param("eventId", eventId.value())
                .query(Long.class)
                .single();
    }

    @Test
    void recordsUsageOnceAndIgnoresDuplicateDelivery() {
        QuotaReservation reservation = reserve(400);
        ModelUsageRecorded event = event(reservation, reservation.id(), 120, 45);

        assertThat(service.recordModelUsage(event)).isEqualTo(UsageRecordingResult.RECORDED_TO_RESERVATION);
        assertThat(service.recordModelUsage(event)).isEqualTo(UsageRecordingResult.DUPLICATE_IGNORED);

        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.of(165));
        assertThat(processedCount(event.eventId())).isEqualTo(1);
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void lateEventsAfterCaptureChargeQuotaOnlyBeyondCapturedTotal() {
        QuotaReservation reservation = reserve(400);
        reservationService.captureReservation(reservation.id(), TokenCount.of(100));

        service.recordModelUsage(event(reservation, reservation.id(), 60, 20));
        service.recordModelUsage(event(reservation, reservation.id(), 30, 0));

        QuotaReservation stored = reservationService.getReservation(reservation.id());
        assertThat(stored.recordedTokens()).isEqualTo(TokenCount.of(110));
        assertThat(stored.usedTokens()).isEqualTo(TokenCount.of(110));
        assertThat(quota().usedTokens()).isEqualTo(TokenCount.of(110));
        assertThat(quota().reservedTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void unknownReservationRollsBackProcessedRecord() {
        QuotaReservation reservation = reserve(400);
        ModelUsageRecorded unknown = event(reservation, ReservationId.newId(), 10, 1);

        assertThatThrownBy(() -> service.recordModelUsage(unknown))
                .isInstanceOf(QuotaReservationNotFoundException.class);
        assertThat(processedCount(unknown.eventId())).isZero();
    }

    @Test
    void concurrentDuplicateDeliveriesAreCountedOnce() throws Exception {
        QuotaReservation reservation = reserve(400);
        ModelUsageRecorded event = event(reservation, reservation.id(), 50, 5);
        int deliveries = 4;
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService executor = Executors.newFixedThreadPool(deliveries);
        try {
            List<Future<UsageRecordingResult>> results = new ArrayList<>();
            for (int i = 0; i < deliveries; i++) {
                results.add(executor.submit(() -> {
                    start.await();
                    return service.recordModelUsage(event);
                }));
            }
            start.countDown();
            List<UsageRecordingResult> outcomes = new ArrayList<>();
            for (Future<UsageRecordingResult> result : results) {
                outcomes.add(result.get(10, TimeUnit.SECONDS));
            }

            assertThat(outcomes)
                    .containsOnlyOnce(UsageRecordingResult.RECORDED_TO_RESERVATION)
                    .filteredOn(r -> r == UsageRecordingResult.DUPLICATE_IGNORED)
                    .hasSize(deliveries - 1);
        } finally {
            executor.shutdownNow();
        }
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.of(55));
    }
}
