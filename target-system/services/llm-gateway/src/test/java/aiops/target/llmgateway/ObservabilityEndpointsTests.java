package aiops.target.llmgateway;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.boot.test.web.server.LocalServerPort;

/**
 * * 실험에 필요한 관측 엔드포인트 노출 확인 (compose healthcheck, Prometheus 수집의 전제). 실제 HTTP 포트 대상 호출.
 *
 * <p>SSM 조회 비활성, AWS 엔드포인트는 닫힌 로컬 포트: 실제 AWS·Floci 접속 차단.
 *
 * <p>서버와 호출을 127.0.0.1로 고정한다. {@code localhost}는 IPv6 {@code ::1}로 먼저 풀려, 같은 포트 번호를 쓰는 다른 루프백
 * 리스너(SSH 전달, 다른 테스트 JVM, 컨테이너 포트 게시)가 404를 돌려줄 수 있다 (#24).
 */
@SpringBootTest(
        webEnvironment = WebEnvironment.RANDOM_PORT,
        properties = {
            "server.address=127.0.0.1",
            "aiops.target.parameter-store.enabled=false",
            "aiops.target.aws.endpoint-url=http://127.0.0.1:9"
        })
@AutoConfigureMetrics
class ObservabilityEndpointsTests {

    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    @LocalServerPort
    int port;

    @Test
    void healthIsUp() throws Exception {
        HttpResponse<String> response = get("/actuator/health");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body()).contains("\"status\":\"UP\"");
    }

    @Test
    void prometheusEndpointExposesJvmMetricsTaggedWithApplication() throws Exception {
        HttpResponse<String> response = get("/actuator/prometheus");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body()).contains("jvm_memory_used_bytes").contains("application=\"llm-gateway\"");
    }

    @Test
    void prometheusEndpointExposesUsageEventSendCountersBySuccessAndFailure() throws Exception {
        String body = get("/actuator/prometheus").body();

        assertThat(body)
                .containsPattern("messaging_client_sent_messages_total\\{[^}]*error_type=\"\"")
                .containsPattern("messaging_client_sent_messages_total\\{[^}]*error_type=\"UPSTREAM_TIMEOUT\"")
                .containsPattern("messaging_client_sent_messages_total\\{[^}]*error_type=\"UPSTREAM_UNAVAILABLE\"");
    }

    private HttpResponse<String> get(String path) throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
        return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
