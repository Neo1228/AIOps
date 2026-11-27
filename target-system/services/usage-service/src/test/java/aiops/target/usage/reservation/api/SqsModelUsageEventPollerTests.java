package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.api.RecordingAwsJsonServer.Response;
import aiops.target.usage.reservation.application.ModelUsageService;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.ReservationId;
import aiops.target.usage.reservation.infrastructure.InMemoryProcessedEventRepository;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.BooleanSupplier;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.awscore.retry.AwsRetryStrategy;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import tools.jackson.databind.json.JsonMapper;

/** SQS AWS JSON 프로토콜 왕복: 프로세스 내 HTTP 서버가 SQS 역할. 수신·확인(DeleteMessage)·재시도·정지 검증. */
class SqsModelUsageEventPollerTests {

    private static final String QUEUE = "model-usage-events";
    private static final String RECEIVE = "AmazonSQS.ReceiveMessage";
    private static final String DELETE = "AmazonSQS.DeleteMessage";
    private static final String GET_QUEUE_URL = "AmazonSQS.GetQueueUrl";
    private static final Response EMPTY_RECEIVE = new Response(200, "{\"Messages\":[]}", Duration.ofMillis(50));

    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private final InMemoryQuotaReservationRepository reservations = new InMemoryQuotaReservationRepository();
    private RecordingAwsJsonServer sqsServer;
    private SqsClient sqs;
    private SqsModelUsageEventPoller poller;

    @BeforeEach
    void setUp() throws IOException {
        sqsServer = new RecordingAwsJsonServer();
        sqsServer.respond(
                GET_QUEUE_URL,
                Response.ok("{\"QueueUrl\":\"" + sqsServer.endpoint() + "/000000000000/" + QUEUE + "\"}"));
        sqsServer.respond(RECEIVE, EMPTY_RECEIVE);
        sqsServer.respond(DELETE, Response.ok("{}"));
        sqs = SqsClient.builder()
                .region(Region.US_EAST_1)
                .endpointOverride(sqsServer.endpoint())
                .credentialsProvider(RecordingAwsJsonServer.CREDENTIALS)
                .checksumValidationEnabled(false)
                .httpClientBuilder(Apache5HttpClient.builder())
                .overrideConfiguration(
                        c -> c.apiCallTimeout(Duration.ofSeconds(2)).retryStrategy(AwsRetryStrategy.doNotRetry()))
                .build();

        WorkspaceId workspace = new WorkspaceId(UUID.fromString("9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a"));
        InMemoryTokenQuotaRepository tokenQuotas = new InMemoryTokenQuotaRepository();
        tokenQuotas.put(new TokenQuota(
                workspace,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(1_000),
                TokenCount.ZERO,
                TokenCount.ZERO));
        Instant now = Instant.parse("2026-11-27T10:00:00Z");
        reservations.add(
                QuotaReservation.reserve(
                        new ReservationId(UUID.fromString("1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f")),
                        workspace,
                        new AgentRunId(UUID.fromString("8a7b6c5d-4e3f-4a1b-8c2d-1e0f9a8b7c6d")),
                        new IdempotencyKey("key-1"),
                        TokenCount.of(400),
                        now,
                        Duration.ofMinutes(5)),
                "reserveQuota");
        InMemoryProcessedEventRepository processedEvents = new InMemoryProcessedEventRepository();
        ModelUsageService service = new ModelUsageService(
                processedEvents,
                reservations,
                tokenQuotas,
                new InMemoryTransactions(processedEvents, reservations, tokenQuotas),
                Clock.fixed(now, ZoneOffset.UTC));
        poller = new SqsModelUsageEventPoller(
                sqs,
                QUEUE,
                new ModelUsageEventListener(service, QUEUE, meterRegistry),
                new SqsModelUsageEventPoller.Settings(Duration.ofSeconds(1), 10, Duration.ofMillis(50), true),
                meterRegistry);
    }

    @AfterEach
    void tearDown() {
        poller.stop();
        sqs.close();
        sqsServer.close();
    }

    private String receiveResponse(String receiptHandle, String body) {
        return jsonMapper.writeValueAsString(Map.of(
                "Messages",
                List.of(Map.of(
                        "MessageId",
                        "id-" + receiptHandle,
                        "ReceiptHandle",
                        receiptHandle,
                        "Body",
                        body,
                        "Attributes",
                        Map.of("ApproximateReceiveCount", "1")))));
    }

    private static void await(BooleanSupplier condition) throws InterruptedException {
        long deadline = System.nanoTime() + Duration.ofSeconds(5).toNanos();
        while (!condition.getAsBoolean()) {
            if (System.nanoTime() > deadline) {
                throw new AssertionError("condition not met within 5s");
            }
            Thread.sleep(20);
        }
    }

    private long recordedTokens() {
        return reservations
                .findById(new ReservationId(UUID.fromString("1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f")))
                .orElseThrow()
                .recordedTokens()
                .value();
    }

    @Test
    void processedMessageIsDeletedAndInvalidMessageIsLeftOnQueue() throws Exception {
        sqsServer.enqueue(RECEIVE, Response.ok(receiveResponse("valid-1", ModelUsageRecordedMessageTests.VALID)));
        sqsServer.enqueue(RECEIVE, Response.ok(receiveResponse("invalid-1", "{\"event_type\":\"Other\"}")));

        poller.start();
        await(() -> sqsServer.requests(RECEIVE).size() >= 3);

        assertThat(recordedTokens()).isEqualTo(165);
        assertThat(sqsServer.requests(DELETE)).hasSize(1);
        assertThat(sqsServer.requests(DELETE).getFirst().body()).contains("\"ReceiptHandle\":\"valid-1\"");
        assertThat(sqsServer.requests(RECEIVE).getFirst().body())
                .contains("\"WaitTimeSeconds\":1")
                .contains("\"MaxNumberOfMessages\":10");
        assertThat(meterRegistry
                        .get(SqsModelUsageEventPoller.CONSUMED_MESSAGES)
                        .counter()
                        .count())
                .isEqualTo(2);
    }

    @Test
    void receiveFailureIsRetriedAfterBackoff() throws Exception {
        sqsServer.enqueue(GET_QUEUE_URL, new Response(400, "{\"__type\":\"QueueDoesNotExist\"}", Duration.ZERO));
        sqsServer.enqueue(RECEIVE, Response.ok(receiveResponse("valid-1", ModelUsageRecordedMessageTests.VALID)));

        poller.start();
        await(() -> sqsServer.requests(DELETE).size() == 1);

        assertThat(sqsServer.requests(GET_QUEUE_URL)).hasSize(2);
        assertThat(recordedTokens()).isEqualTo(165);
    }

    @Test
    void stopWaitsForInFlightReceiveAndEndsPolling() throws Exception {
        poller.start();
        await(() -> !sqsServer.requests(RECEIVE).isEmpty());
        assertThat(poller.isRunning()).isTrue();

        long started = System.nanoTime();
        poller.stop();
        Duration stopDuration = Duration.ofNanos(System.nanoTime() - started);
        int receivesAfterStop = sqsServer.requests(RECEIVE).size();
        Thread.sleep(200);

        assertThat(poller.isRunning()).isFalse();
        assertThat(stopDuration).isLessThan(Duration.ofSeconds(2));
        assertThat(sqsServer.requests(RECEIVE)).hasSize(receivesAfterStop);
    }

    @Test
    void restartKeepsSingleWorkerThread() throws Exception {
        poller.start();
        await(() -> !sqsServer.requests(RECEIVE).isEmpty());
        poller.stop();
        poller.start();
        int receivesBefore = sqsServer.requests(RECEIVE).size();
        await(() -> sqsServer.requests(RECEIVE).size() > receivesBefore);

        long workers = Thread.getAllStackTraces().keySet().stream()
                .filter(thread -> thread.getName().equals("usage-event-poller") && thread.isAlive())
                .count();
        assertThat(workers).isEqualTo(1);
    }
}
