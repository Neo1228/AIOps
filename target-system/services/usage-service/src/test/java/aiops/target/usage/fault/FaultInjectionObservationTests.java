package aiops.target.usage.fault;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.boot.test.web.server.LocalServerPort;

/**
 * 주입 제어 요청의 HTTP 관측 제외: 관리 API 호출이 {@code http_server_requests} 지표에 남지 않음 (관측 데이터의 주입 흔적 방지).
 *
 * <p>DB 비의존 실행 (ObservabilityEndpointsTests와 같은 설정). 점유 요청은 DB 필요 → 조회만 호출.
 */
@SpringBootTest(
        webEnvironment = WebEnvironment.RANDOM_PORT,
        properties = {
            "server.address=127.0.0.1",
            "spring.flyway.enabled=false",
            "management.health.db.enabled=false",
            "aiops.target.usage-events.consumer.enabled=false",
            "aiops.target.parameter-store.enabled=false",
            "spring.datasource.hikari.connection-timeout=250",
            FaultInjectionConfiguration.ENABLED_PROPERTY + "=true"
        })
@AutoConfigureMetrics
class FaultInjectionObservationTests {

    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    @LocalServerPort
    int port;

    @Test
    void adminRequestsAreNotRecordedInHttpServerMetrics() throws Exception {
        HttpResponse<String> admin = get("/admin/faults/db-connection-hold");
        get("/v1/workspaces/" + UUID.randomUUID() + "/quota"); // 대조군: 일반 요청은 기록

        String metrics = get("/actuator/prometheus").body();

        assertThat(admin.statusCode()).isEqualTo(200);
        assertThat(admin.body()).contains("\"active\":false");
        assertThat(metrics).contains("http_route=\"/v1/workspaces/{workspace_id}/quota\"");
        assertThat(metrics).doesNotContain("/admin/");
    }

    private HttpResponse<String> get(String path) throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
        return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
