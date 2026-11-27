package aiops.target.llmgateway.invocation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;

import aiops.target.llmgateway.invocation.domain.AgentRunId;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelInvocationId;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.ReservationId;
import aiops.target.llmgateway.invocation.domain.TokenUsage;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.llmgateway.invocation.domain.WorkspaceId;
import aiops.target.llmgateway.invocation.infrastructure.RecordingAwsJsonServer.Response;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.awscore.retry.AwsRetryStrategy;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** SQS AWS JSON 프로토콜 왕복 검증: 프로세스 내 HTTP 서버가 SQS 역할. 메시지 본문은 contracts/events 스키마로 검증. */
class SqsModelUsageEventPublisherTests {

    private static final String QUEUE = "model-usage-events";
    private static final String SEND = "AmazonSQS.SendMessage";
    private static final Traceparent TRACEPARENT =
            new Traceparent("00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01");

    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private final ModelUsageRecordedSchema schema = new ModelUsageRecordedSchema();
    private RecordingAwsJsonServer sqsServer;
    private SqsClient sqs;
    private SqsModelUsageEventPublisher publisher;

    private final ModelUsageRecorded event = new ModelUsageRecorded(
            UUID.randomUUID(),
            Instant.parse("2026-11-27T10:00:01.234Z"),
            new ModelInvocationId(UUID.randomUUID()),
            new AgentRunId(UUID.randomUUID()),
            new ReservationId(UUID.randomUUID()),
            new WorkspaceId(UUID.randomUUID()),
            new ModelAlias("aiops-chat-small"),
            "aiops-chat-small",
            new TokenUsage(21, 2));

    @BeforeEach
    void setUp() throws IOException {
        sqsServer = new RecordingAwsJsonServer();
        sqsServer.respond(
                "AmazonSQS.GetQueueUrl",
                Response.ok("{\"QueueUrl\":\"" + sqsServer.endpoint() + "/000000000000/" + QUEUE + "\"}"));
        sqsServer.respond(SEND, Response.ok("{\"MessageId\":\"m-1\"}"));
        sqs = SqsClient.builder()
                .region(Region.US_EAST_1)
                .endpointOverride(sqsServer.endpoint())
                .credentialsProvider(RecordingAwsJsonServer.CREDENTIALS)
                .checksumValidationEnabled(false)
                .httpClientBuilder(Apache5HttpClient.builder())
                .overrideConfiguration(
                        c -> c.apiCallTimeout(Duration.ofMillis(500)).retryStrategy(AwsRetryStrategy.doNotRetry()))
                .build();
        publisher = new SqsModelUsageEventPublisher(sqs, QUEUE, meterRegistry);
    }

    @AfterEach
    void tearDown() {
        sqs.close();
        sqsServer.close();
    }

    private JsonNode sentRequest() {
        assertThat(sqsServer.requests(SEND)).hasSize(1);
        return jsonMapper.readTree(sqsServer.requests(SEND).getFirst().body());
    }

    private double sentMessages(String errorType) {
        return meterRegistry
                .get(SqsModelUsageEventPublisher.SENT_MESSAGES)
                .tag("error.type", errorType)
                .counter()
                .count();
    }

    @Test
    void sendsMessageBodyConformingToEventSchema() {
        publisher.publish(event, Optional.of(TRACEPARENT));

        JsonNode request = sentRequest();
        assertThat(request.get("QueueUrl").asString()).endsWith("/" + QUEUE);
        String body = request.get("MessageBody").asString();
        assertThat(schema.violations(body)).isEmpty();
        JsonNode message = jsonMapper.readTree(body);
        assertThat(message.get("event_id").asString()).isEqualTo(event.eventId().toString());
        assertThat(message.get("occurred_at").asString()).isEqualTo("2026-11-27T10:00:01.234Z");
        JsonNode payload = message.get("payload");
        assertThat(payload.get("invocation_id").asString())
                .isEqualTo(event.invocationId().toString());
        assertThat(payload.get("reservation_id").asString())
                .isEqualTo(event.reservationId().toString());
        assertThat(payload.get("request_model").asString()).isEqualTo("aiops-chat-small");
        assertThat(payload.get("input_tokens").asLong()).isEqualTo(21);
        assertThat(payload.get("output_tokens").asLong()).isEqualTo(2);
        assertThat(sentMessages("")).isEqualTo(1);
    }

    @Test
    void schemaRejectsMessageMissingRequiredPayloadField() {
        publisher.publish(event, Optional.empty());
        JsonNode message = jsonMapper.readTree(sentRequest().get("MessageBody").asString());
        ((tools.jackson.databind.node.ObjectNode) message.get("payload")).remove("reservation_id");

        assertThat(schema.violations(jsonMapper.writeValueAsString(message))).isNotEmpty();
    }

    @Test
    void sendsTraceparentAsMessageAttribute() {
        publisher.publish(event, Optional.of(TRACEPARENT));

        JsonNode attribute = sentRequest().get("MessageAttributes").get("traceparent");
        assertThat(attribute.get("DataType").asString()).isEqualTo("String");
        assertThat(attribute.get("StringValue").asString()).isEqualTo(TRACEPARENT.value());
    }

    @Test
    void omitsMessageAttributesWithoutTraceparent() {
        publisher.publish(event, Optional.empty());

        assertThat(sentRequest().has("MessageAttributes")).isFalse();
    }

    @Test
    void recordsFailureWithoutThrowingWhenQueueRejectsMessage() {
        sqsServer.respond(SEND, new Response(500, "{\"__type\":\"InternalError\"}"));

        assertThatCode(() -> publisher.publish(event, Optional.empty())).doesNotThrowAnyException();

        assertThat(sentMessages("UPSTREAM_UNAVAILABLE")).isEqualTo(1);
        assertThat(sentMessages("")).isZero();
    }

    @Test
    void recordsTimeoutWithoutThrowingWhenQueueIsSlow() {
        // 게이트를 열지 않음: 응답 없이 클라이언트 timeout 경로만 시험
        CountDownLatch queueSlow = new CountDownLatch(1);
        sqsServer.respond(SEND, new Response(200, "{\"MessageId\":\"m-1\"}", queueSlow));
        try {
            assertThatCode(() -> publisher.publish(event, Optional.empty())).doesNotThrowAnyException();

            assertThat(sentMessages("UPSTREAM_TIMEOUT")).isEqualTo(1);
        } finally {
            queueSlow.countDown();
        }
    }
}
