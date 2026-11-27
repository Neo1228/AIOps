package aiops.target.shared.ssm;

import static org.assertj.core.api.Assertions.assertThat;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.ssm.SsmClient;

/** 실제 SSM 클라이언트를 로컬 HTTP 응답 서버에 붙여 응답 해석을 확인한다 (AWS 호출 없음). */
class SsmParameterStoreTests {

    private HttpServer server;
    private SsmClient ssm;
    private volatile String reply;
    private volatile int status;

    @BeforeEach
    void start() throws IOException {
        server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.createContext("/", exchange -> {
            byte[] body = reply.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/x-amz-json-1.1");
            exchange.sendResponseHeaders(status, body.length);
            try (OutputStream out = exchange.getResponseBody()) {
                out.write(body);
            }
        });
        server.start();
        ssm = SsmClient.builder()
                .region(Region.AP_NORTHEAST_2)
                .endpointOverride(
                        URI.create("http://127.0.0.1:" + server.getAddress().getPort()))
                .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create("test", "test")))
                .build();
    }

    @AfterEach
    void stop() {
        ssm.close();
        server.stop(0);
    }

    @Test
    void returnsValueOfExistingParameter() {
        status = 200;
        reply = "{\"Parameter\":{\"Name\":\"/aiops/target/chat-api/x\",\"Type\":\"String\",\"Value\":\"25s\"}}";

        assertThat(new SsmParameterStore(ssm).findValue("/aiops/target/chat-api/x"))
                .contains("25s");
    }

    @Test
    void returnsEmptyWhenParameterIsMissing() {
        status = 400;
        reply = "{\"__type\":\"ParameterNotFound\",\"message\":\"parameter not found\"}";

        assertThat(new SsmParameterStore(ssm).findValue("/aiops/target/chat-api/x"))
                .isEmpty();
    }

    @Test
    void returnsEmptyWhenLookupFails() {
        status = 400;
        reply = "{\"__type\":\"ValidationException\",\"message\":\"rejected\"}";

        assertThat(new SsmParameterStore(ssm).findValue("/aiops/target/chat-api/x"))
                .isEmpty();
    }
}
