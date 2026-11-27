package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.application.ModelUsageService;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.ReservationId;
import aiops.target.usage.reservation.infrastructure.InMemoryProcessedEventRepository;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/** 메시지 1건의 확인(ack) 판정과 지표: 메모리 저장소 기반 실제 유스케이스. */
class ModelUsageEventListenerTests {

    private static final String QUEUE = "model-usage-events";
    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private final InMemoryProcessedEventRepository processedEvents = new InMemoryProcessedEventRepository();
    private final InMemoryQuotaReservationRepository reservations = new InMemoryQuotaReservationRepository();
    private final InMemoryTokenQuotaRepository tokenQuotas = new InMemoryTokenQuotaRepository();
    private ModelUsageEventListener listener;
    private QuotaReservation reservation;

    @BeforeEach
    void setUp() {
        WorkspaceId workspace = new WorkspaceId(UUID.fromString("9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a"));
        tokenQuotas.put(new TokenQuota(
                workspace,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(1_000),
                TokenCount.ZERO,
                TokenCount.ZERO));
        reservation = QuotaReservation.reserve(
                new ReservationId(UUID.fromString("1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f")),
                workspace,
                new AgentRunId(UUID.fromString("8a7b6c5d-4e3f-4a1b-8c2d-1e0f9a8b7c6d")),
                new IdempotencyKey("key-1"),
                TokenCount.of(400),
                NOW,
                Duration.ofMinutes(5));
        reservations.add(reservation, "reserveQuota");
        ModelUsageService service = new ModelUsageService(
                processedEvents,
                reservations,
                tokenQuotas,
                new InMemoryTransactions(processedEvents, reservations, tokenQuotas),
                Clock.fixed(NOW, ZoneOffset.UTC));
        listener = new ModelUsageEventListener(service, QUEUE, meterRegistry);
    }

    private long processed(String errorType) {
        return meterRegistry
                .get(ModelUsageEventListener.PROCESS_DURATION)
                .tag("error.type", errorType)
                .timer()
                .count();
    }

    private double duplicates() {
        return meterRegistry.get(ModelUsageEventListener.DUPLICATES).counter().count();
    }

    @Test
    void processedEventIsAcknowledgedAndRecordedAsSuccess() {
        MessageDisposition disposition = listener.onMessage("m-1", ModelUsageRecordedMessageTests.VALID, 1);

        assertThat(disposition).isEqualTo(MessageDisposition.ACKNOWLEDGE);
        assertThat(reservations.findById(reservation.id()).orElseThrow().recordedTokens())
                .isEqualTo(TokenCount.of(165));
        assertThat(processed("")).isEqualTo(1);
        assertThat(duplicates()).isZero();
    }

    @Test
    void duplicateDeliveryIsAcknowledgedAndCountedWithoutDoubleCounting() {
        listener.onMessage("m-1", ModelUsageRecordedMessageTests.VALID, 1);

        MessageDisposition second = listener.onMessage("m-1", ModelUsageRecordedMessageTests.VALID, 2);

        assertThat(second).isEqualTo(MessageDisposition.ACKNOWLEDGE);
        assertThat(reservations.findById(reservation.id()).orElseThrow().recordedTokens())
                .isEqualTo(TokenCount.of(165));
        assertThat(duplicates()).isEqualTo(1);
        assertThat(processed("")).isEqualTo(2);
    }

    @Test
    void contractViolationIsRetainedForDeadLetterQueue() {
        String invalid = ModelUsageRecordedMessageTests.VALID.replace("\"schema_version\": 1", "\"schema_version\": 9");

        assertThat(listener.onMessage("m-2", invalid, 1)).isEqualTo(MessageDisposition.RETAIN);
        assertThat(processed(ModelUsageEventListener.INVALID_REQUEST)).isEqualTo(1);
        assertThat(processedEvents.size()).isZero();
    }

    @Test
    void workspaceMismatchIsRetainedAsInvalidRequest() {
        String otherWorkspace = ModelUsageRecordedMessageTests.VALID.replace(
                "9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a", "00000000-0000-4000-8000-000000000001");

        assertThat(listener.onMessage("m-3", otherWorkspace, 1)).isEqualTo(MessageDisposition.RETAIN);
        assertThat(processed(ModelUsageEventListener.INVALID_REQUEST)).isEqualTo(1);
    }

    @Test
    void unknownReservationIsRetained() {
        String unknown = ModelUsageRecordedMessageTests.VALID.replace(
                "1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f", "2c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f");

        assertThat(listener.onMessage("m-4", unknown, 1)).isEqualTo(MessageDisposition.RETAIN);
        assertThat(processed(ModelUsageEventListener.RESERVATION_NOT_FOUND)).isEqualTo(1);
    }

    @Test
    void storageFailureIsRetainedForRedelivery() {
        processedEvents.failNextAdd(new IllegalStateException("database unavailable"));

        assertThat(listener.onMessage("m-5", ModelUsageRecordedMessageTests.VALID, 1))
                .isEqualTo(MessageDisposition.RETAIN);
        assertThat(processed(ModelUsageEventListener.INTERNAL_ERROR)).isEqualTo(1);
        assertThat(listener.onMessage("m-5", ModelUsageRecordedMessageTests.VALID, 2))
                .isEqualTo(MessageDisposition.ACKNOWLEDGE);
    }
}
