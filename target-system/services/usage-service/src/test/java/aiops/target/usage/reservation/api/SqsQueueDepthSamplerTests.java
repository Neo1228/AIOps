package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.reservation.api.RecordingAwsJsonServer.Response;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.time.Duration;
import java.util.List;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.awscore.retry.AwsRetryStrategy;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;

/** 큐 적체 gauge: 프로세스 내 HTTP 서버가 SQS 역할. 값 반영, 큐별 독립, 실패 시 NaN과 복구 검증. */
class SqsQueueDepthSamplerTests {

    private static final String MAIN = "model-usage-events";
    private static final String DLQ = "model-usage-events-dlq";
    private static final String GET_QUEUE_URL = "AmazonSQS.GetQueueUrl";
    private static final String GET_QUEUE_ATTRIBUTES = "AmazonSQS.GetQueueAttributes";

    private final MeterRegistry meterRegistry = new SimpleMeterRegistry();
    private RecordingAwsJsonServer sqsServer;
    private SqsClient sqs;
    private SqsQueueDepthSampler sampler;

    @BeforeEach
    void setUp() throws IOException {
        sqsServer = new RecordingAwsJsonServer();
        sqsServer.respond(
                GET_QUEUE_URL,
                Response.ok("{\"QueueUrl\":\"" + sqsServer.endpoint() + "/000000000000/" + MAIN + "\"}"));
        sqs = SqsClient.builder()
                .region(Region.US_EAST_1)
                .endpointOverride(sqsServer.endpoint())
                .credentialsProvider(RecordingAwsJsonServer.CREDENTIALS)
                .checksumValidationEnabled(false)
                .httpClientBuilder(Apache5HttpClient.builder())
                .overrideConfiguration(c -> c.retryStrategy(AwsRetryStrategy.doNotRetry()))
                .build();
        sampler = new SqsQueueDepthSampler(sqs, List.of(MAIN, DLQ), Duration.ofSeconds(2), meterRegistry);
    }

    @AfterEach
    void tearDown() {
        sqs.close();
        sqsServer.close();
    }

    private double gauge(String queue, String state) {
        return meterRegistry
                .get(SqsQueueDepthSampler.METRIC)
                .tag("messaging.destination.name", queue)
                .tag("state", state)
                .gauge()
                .value();
    }

    private static Response attributes(int visible, int inFlight, int delayed) {
        return Response.ok("{\"Attributes\":{\"ApproximateNumberOfMessages\":\"" + visible
                + "\",\"ApproximateNumberOfMessagesNotVisible\":\"" + inFlight
                + "\",\"ApproximateNumberOfMessagesDelayed\":\"" + delayed + "\"}}");
    }

    @Test
    void exposesNanForEveryQueueAndStateBeforeFirstSample() {
        for (String queue : List.of(MAIN, DLQ)) {
            for (String state : List.of("visible", "in_flight", "delayed")) {
                assertThat(gauge(queue, state)).isNaN();
            }
        }
    }

    @Test
    void reflectsApproximateMessageCountsPerQueueAndState() {
        sqsServer.enqueue(GET_QUEUE_ATTRIBUTES, attributes(7, 3, 1));
        sqsServer.enqueue(GET_QUEUE_ATTRIBUTES, attributes(2, 0, 0));

        sampler.sample();

        assertThat(gauge(MAIN, "visible")).isEqualTo(7);
        assertThat(gauge(MAIN, "in_flight")).isEqualTo(3);
        assertThat(gauge(MAIN, "delayed")).isEqualTo(1);
        assertThat(gauge(DLQ, "visible")).isEqualTo(2);
        assertThat(gauge(DLQ, "in_flight")).isZero();
    }

    @Test
    void marksQueueUnknownWhenSampleFailsAndRecoversOnNextSample() {
        sqsServer.respond(GET_QUEUE_ATTRIBUTES, attributes(4, 0, 0));
        sampler.sample();
        assertThat(gauge(MAIN, "visible")).isEqualTo(4);

        sqsServer.respond(GET_QUEUE_ATTRIBUTES, new Response(500, "{\"__type\":\"InternalFailure\"}"));
        sampler.sample();
        assertThat(gauge(MAIN, "visible")).isNaN();
        assertThat(gauge(DLQ, "visible")).isNaN();

        sqsServer.respond(GET_QUEUE_ATTRIBUTES, attributes(0, 0, 0));
        sampler.sample();
        assertThat(gauge(MAIN, "visible")).isZero();
    }
}
