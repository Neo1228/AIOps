package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.UsageDatabaseTest;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.reservation.application.ModelUsageService;
import aiops.target.usage.reservation.application.QuotaReservationService;
import aiops.target.usage.reservation.application.ReserveQuotaCommand;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.ReservationId;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.net.URI;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.function.BooleanSupplier;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.simple.JdbcClient;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.Message;
import software.amazon.awssdk.services.sqs.model.QueueAttributeName;

/**
 * Floci SQS(localhost:4566) 대상 소비 경로: 처리 메시지 삭제, 중복 전달 1회 반영, 처리 실패 메시지의 DLQ 이동.
 *
 * <p>테스트 전용 큐 쌍(VisibilityTimeout 1s, maxReceiveCount 5) 생성·삭제. 실제 큐 {@code model-usage-events} 미사용. 선행: {@code make up}.
 */
@UsageDatabaseTest
class SqsModelUsageEventConsumerIntegrationTests {

    private static final int MAX_RECEIVE_COUNT = 5;

    @Autowired
    ModelUsageService modelUsageService;

    @Autowired
    QuotaReservationService reservationService;

    @Autowired
    JdbcClient jdbcClient;

    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private final List<String> queueUrls = new ArrayList<>();
    private TestWorkspaces workspaces;
    private SqsClient sqs;
    private SqsModelUsageEventPoller poller;
    private String queueUrl;
    private String deadLetterQueueUrl;

    @BeforeEach
    void setUp() {
        workspaces = new TestWorkspaces(jdbcClient);
        sqs = SqsClient.builder()
                .region(Region.US_EAST_1)
                .endpointOverride(URI.create(Optional.ofNullable(System.getenv("AWS_ENDPOINT_URL"))
                        .filter(value -> !value.isBlank())
                        .orElse("http://localhost:4566")))
                .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create("test", "test")))
                .build();
        String queueName = "usage-events-it-" + UUID.randomUUID().toString().substring(0, 8);
        deadLetterQueueUrl = createQueue(queueName + "-dlq", Map.of());
        String deadLetterArn = sqs.getQueueAttributes(
                        r -> r.queueUrl(deadLetterQueueUrl).attributeNames(QueueAttributeName.QUEUE_ARN))
                .attributes()
                .get(QueueAttributeName.QUEUE_ARN);
        queueUrl = createQueue(
                queueName,
                Map.of(
                        QueueAttributeName.VISIBILITY_TIMEOUT,
                        "1",
                        QueueAttributeName.REDRIVE_POLICY,
                        "{\"deadLetterTargetArn\":\"" + deadLetterArn + "\",\"maxReceiveCount\":\"" + MAX_RECEIVE_COUNT
                                + "\"}"));
        poller = new SqsModelUsageEventPoller(
                sqs,
                queueName,
                new ModelUsageEventListener(modelUsageService, queueName, meterRegistry),
                new SqsModelUsageEventPoller.Settings(Duration.ofSeconds(1), 10, Duration.ofMillis(200), true),
                meterRegistry);
    }

    @AfterEach
    void tearDown() {
        poller.stop();
        for (String url : queueUrls) {
            sqs.deleteQueue(r -> r.queueUrl(url));
        }
        sqs.close();
        workspaces.deleteAll();
    }

    private String createQueue(String name, Map<QueueAttributeName, String> attributes) {
        String url =
                sqs.createQueue(r -> r.queueName(name).attributes(attributes)).queueUrl();
        queueUrls.add(url);
        return url;
    }

    private QuotaReservation reserve() {
        ReservationId id = reservationService.reserveQuota(new ReserveQuotaCommand(
                workspaces.create(1_000),
                new AgentRunId(UUID.randomUUID()),
                TokenCount.of(400),
                new IdempotencyKey("it-" + UUID.randomUUID())));
        return reservationService.getReservation(id);
    }

    private static String body(UUID eventId, QuotaReservation reservation, ReservationId target) {
        return """
                {"event_id":"%s","event_type":"ModelUsageRecorded","schema_version":1,
                 "occurred_at":"2026-11-27T10:00:00Z","producer":"llm-gateway",
                 "payload":{"invocation_id":"%s","run_id":"%s","reservation_id":"%s","workspace_id":"%s",
                  "request_model":"aiops-chat-small","response_model":"qwen2.5:0.5b","input_tokens":120,"output_tokens":45}}
                """.formatted(eventId, UUID.randomUUID(), reservation.runId(), target, reservation.workspaceId());
    }

    private void send(String body) {
        sqs.sendMessage(r -> r.queueUrl(queueUrl).messageBody(body));
    }

    private int messagesIn(String url) {
        Map<QueueAttributeName, String> attributes = sqs.getQueueAttributes(r -> r.queueUrl(url)
                        .attributeNames(
                                QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES,
                                QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES_NOT_VISIBLE))
                .attributes();
        return Integer.parseInt(attributes.get(QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES))
                + Integer.parseInt(attributes.get(QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES_NOT_VISIBLE));
    }

    private static void await(Duration timeout, BooleanSupplier condition) throws InterruptedException {
        long deadline = System.nanoTime() + timeout.toNanos();
        while (!condition.getAsBoolean()) {
            if (System.nanoTime() > deadline) {
                throw new AssertionError("condition not met within " + timeout);
            }
            Thread.sleep(200);
        }
    }

    private double processed(String errorType) {
        return meterRegistry
                .get(ModelUsageEventListener.PROCESS_DURATION)
                .tag("error.type", errorType)
                .timer()
                .count();
    }

    @Test
    void processedAndDuplicateMessagesAreDeletedAndCountedOnce() throws Exception {
        QuotaReservation reservation = reserve();
        String event = body(UUID.randomUUID(), reservation, reservation.id());
        poller.start();

        send(event);
        send(event); // 같은 event_id 재전달 (발행 재시도 상황)

        await(Duration.ofSeconds(15), () -> processed("") == 2 && messagesIn(queueUrl) == 0);
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.of(165));
        assertThat(meterRegistry
                        .get(ModelUsageEventListener.DUPLICATES)
                        .counter()
                        .count())
                .isEqualTo(1);
        assertThat(messagesIn(deadLetterQueueUrl)).isZero();
    }

    @Test
    void failedMessagesMoveToDeadLetterQueueAfterMaxReceiveCount() throws Exception {
        QuotaReservation reservation = reserve();
        String invalid = "{\"event_type\":\"ModelUsageRecorded\",\"schema_version\":2}";
        String unknownReservation = body(UUID.randomUUID(), reservation, ReservationId.newId());
        poller.start();

        send(invalid);
        send(unknownReservation);

        await(Duration.ofSeconds(40), () -> messagesIn(deadLetterQueueUrl) == 2 && messagesIn(queueUrl) == 0);
        List<String> deadLettered = sqs
                .receiveMessage(r ->
                        r.queueUrl(deadLetterQueueUrl).maxNumberOfMessages(10).waitTimeSeconds(1))
                .messages()
                .stream()
                .map(Message::body)
                .toList();
        assertThat(deadLettered).containsExactlyInAnyOrder(invalid, unknownReservation);
        assertThat(processed(ModelUsageEventListener.INVALID_REQUEST)).isEqualTo(MAX_RECEIVE_COUNT);
        assertThat(processed(ModelUsageEventListener.RESERVATION_NOT_FOUND)).isEqualTo(MAX_RECEIVE_COUNT);
        assertThat(reservationService.getReservation(reservation.id()).recordedTokens())
                .isEqualTo(TokenCount.ZERO);
    }
}
