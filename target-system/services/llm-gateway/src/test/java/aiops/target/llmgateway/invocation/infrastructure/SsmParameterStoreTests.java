package aiops.target.llmgateway.invocation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.llmgateway.invocation.infrastructure.RecordingAwsJsonServer.Response;
import java.io.IOException;
import java.time.Duration;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.ssm.SsmClient;

/** SSM AWS JSON 프로토콜 왕복 검증: 프로세스 내 HTTP 서버가 SSM 역할. */
class SsmParameterStoreTests {

    private static final String GET_PARAMETER = "AmazonSSM.GetParameter";
    private static final String NAME = "/aiops/target/llm-gateway/llm-provider-read-timeout";

    private RecordingAwsJsonServer ssmServer;
    private SsmClient ssm;

    @BeforeEach
    void setUp() throws IOException {
        ssmServer = new RecordingAwsJsonServer();
        ssm = SsmClient.builder()
                .region(Region.US_EAST_1)
                .endpointOverride(ssmServer.endpoint())
                .credentialsProvider(RecordingAwsJsonServer.CREDENTIALS)
                .httpClientBuilder(Apache5HttpClient.builder())
                .overrideConfiguration(c -> c.apiCallTimeout(Duration.ofSeconds(2)))
                .build();
    }

    @AfterEach
    void tearDown() {
        ssm.close();
        ssmServer.close();
    }

    @Test
    void returnsParameterValue() {
        ssmServer.respond(
                GET_PARAMETER,
                Response.ok("{\"Parameter\":{\"Name\":\"" + NAME
                        + "\",\"Type\":\"String\",\"Value\":\"50ms\",\"Version\":2}}"));

        assertThat(new SsmParameterStore(ssm).findValue(NAME)).contains("50ms");
        assertThat(ssmServer.requests(GET_PARAMETER).getFirst().body()).contains(NAME);
    }

    @Test
    void returnsEmptyWhenParameterIsMissing() {
        ssmServer.respond(GET_PARAMETER, new Response(400, "{\"__type\":\"ParameterNotFound\"}", Duration.ZERO));

        assertThat(new SsmParameterStore(ssm).findValue(NAME)).isEmpty();
    }

    @Test
    void returnsEmptyWhenParameterStoreFails() {
        ssmServer.respond(GET_PARAMETER, new Response(500, "{\"__type\":\"InternalServerError\"}", Duration.ZERO));

        assertThat(new SsmParameterStore(ssm).findValue(NAME)).isEmpty();
    }
}
