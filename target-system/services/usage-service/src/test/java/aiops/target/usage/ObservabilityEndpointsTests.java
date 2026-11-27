package aiops.target.usage;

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
 * 실험에 필요한 관측 엔드포인트 노출 확인 (compose healthcheck, Prometheus 수집의 전제). 실제 HTTP 포트 대상 호출.
 *
 * <p>DB·SQS 비의존 실행: Flyway·DB 헬스·사용량 이벤트 소비 비활성화, 커넥션 풀은 첫 사용 전까지 미연결. DB 포함 확인은 integrationTest
 * {@code DatabasePoolMetricsTests}.
 */
@SpringBootTest(
        webEnvironment = WebEnvironment.RANDOM_PORT,
        properties = {
            "spring.flyway.enabled=false",
            "management.health.db.enabled=false",
            "aiops.target.usage-events.consumer.enabled=false"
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
        assertThat(response.body()).contains("jvm_memory_used_bytes").contains("application=\"usage-service\"");
    }

    @Test
    void prometheusEndpointExposesUsageEventConsumerMetricsBeforeFirstMessage() throws Exception {
        HttpResponse<String> response = get("/actuator/prometheus");

        assertThat(response.body())
                .contains("messaging_client_consumed_messages_total{")
                .contains("aiops_usage_event_duplicates_total{")
                .contains("messaging_process_duration_seconds_count{")
                .contains("error_type=\"\"") // 성공 = 빈 값 (레이블 키 집합 일치, ADR-0006·ADR-0010)
                .contains("error_type=\"INVALID_REQUEST\"")
                .contains("messaging_destination_name=\"model-usage-events\"");
    }

    private HttpResponse<String> get(String path) throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
        return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
