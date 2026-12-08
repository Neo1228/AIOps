package aiops.target.usage;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.sql.Connection;
import java.sql.SQLException;
import java.time.Duration;
import javax.sql.DataSource;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.boot.test.web.server.LocalServerPort;

/**
 * * 실험에 필요한 관측 엔드포인트 노출 확인 (compose healthcheck, Prometheus 수집의 전제). 실제 HTTP 포트 대상 호출.
 *
 * <p>DB·SQS 비의존 실행: Flyway·DB 헬스·사용량 이벤트 소비 비활성화, 커넥션 풀은 첫 사용 전까지 미연결. DB 포함 확인은 integrationTest
 * {@code DatabasePoolMetricsTests}.
 *
 * <p>서버와 호출을 127.0.0.1로 고정한다. {@code localhost}는 IPv6 {@code ::1}로 먼저 풀려, 같은 포트 번호를 쓰는 다른 루프백
 * 리스너(SSH 전달, 다른 테스트 JVM, 컨테이너 포트 게시)가 404를 돌려줄 수 있다 (#24).
 */
@SpringBootTest(
        webEnvironment = WebEnvironment.RANDOM_PORT,
        properties = {
            "server.address=127.0.0.1",
            "spring.flyway.enabled=false",
            "management.health.db.enabled=false",
            "aiops.target.usage-events.consumer.enabled=false",
            "aiops.target.parameter-store.enabled=false",
            "spring.datasource.hikari.connection-timeout=250"
        })
@AutoConfigureMetrics
class ObservabilityEndpointsTests {

    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    @LocalServerPort
    int port;

    @Autowired
    DataSource dataSource;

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

    @Test
    void prometheusEndpointExposesHikariPoolMetrics() throws Exception {
        // P0-05 완료 조건 "HikariCP 지표 노출". 풀은 첫 연결 시도 때 만들어져 지표가 등록되므로 연결을 한 번 시도한다.
        // DB가 떠 있으면 성공, 없으면 짧은 connection-timeout(아래 속성)으로 바로 실패.
        // active·pending·timeout 지표는 풀이 초기화된 뒤에만 등록되므로 DB 가용성에 따라 검사 범위를 나눈다.
        boolean databaseAvailable = false;
        try (Connection ignored = dataSource.getConnection()) {
            assertThat(ignored.isValid(1)).isTrue();
            databaseAvailable = true;
        } catch (SQLException withoutDatabase) {
            // DB 부재 환경: max·jdbc 지표만 검증
        }

        HttpResponse<String> response = get("/actuator/prometheus");

        if (databaseAvailable) {
            assertThat(response.body())
                    .contains("hikaricp_connections_max{")
                    .contains("hikaricp_connections_active{")
                    .contains("hikaricp_connections_pending{")
                    .contains("hikaricp_connections_timeout_total{");
        } else {
            // DB 부재: Hikari 풀 미생성 → 공통 JDBC 풀 지표로 대체 검증
            assertThat(response.body()).contains("jdbc_connections_max{");
        }
    }

    private HttpResponse<String> get(String path) throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
        return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
