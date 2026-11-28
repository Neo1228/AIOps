package aiops.target.usage.fault;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.quota.domain.WorkspaceId;
import com.zaxxer.hikari.HikariDataSource;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.function.BooleanSupplier;
import javax.sql.DataSource;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.jdbc.core.simple.JdbcClient;

/**
 * 커넥션 점유 주입의 실제 HikariCP 풀 효과: Compose PostgreSQL(usage DB) 대상, 풀 3개·획득 대기 1s로 축소한 별도 컨텍스트.
 *
 * <p>풀 전체 점유 → 예약 요청이 커넥션 대기(pending) 후 획득 timeout(500 {@code INTERNAL_ERROR}), 해제·TTL 만료 후 정상 응답.
 */
@SpringBootTest(
        webEnvironment = WebEnvironment.RANDOM_PORT,
        properties = {
            "server.address=127.0.0.1",
            "aiops.target.usage-service.db-max-pool-size=" + DbConnectionHoldIntegrationTests.POOL_SIZE,
            "spring.datasource.hikari.connection-timeout=1000",
            "aiops.target.usage-events.consumer.enabled=false",
            "aiops.target.parameter-store.enabled=false",
            "aiops.target.usage-service.expiry-sweep.interval=1h",
            FaultInjectionConfiguration.ENABLED_PROPERTY + "=true"
        })
@AutoConfigureMetrics
class DbConnectionHoldIntegrationTests {

    static final int POOL_SIZE = 3;
    private static final String HOLD_PATH = "/admin/faults/db-connection-hold";
    private static final Duration CONNECTION_TIMEOUT = Duration.ofSeconds(1);

    private final HttpClient httpClient =
            HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    @LocalServerPort
    int port;

    @Autowired
    JdbcClient jdbcClient;

    @Autowired
    MeterRegistry meterRegistry;

    @Autowired
    DataSource dataSource;

    TestWorkspaces workspaces;
    WorkspaceId workspace;

    @BeforeEach
    void setUp() {
        workspaces = new TestWorkspaces(jdbcClient);
        workspace = workspaces.create(1_000_000);
    }

    @AfterEach
    void tearDown() throws Exception {
        send(HttpRequest.newBuilder(uri(HOLD_PATH)).DELETE());
        workspaces.deleteAll();
    }

    @Test
    void waitingRequestTimesOutWhileAllConnectionsAreHeld() throws Exception {
        HttpResponse<String> held = holdConnections(POOL_SIZE, 60);
        assertThat(held.statusCode()).isEqualTo(200);
        assertThat(held.body()).contains("\"active\":true").contains("\"connections\":" + POOL_SIZE);
        assertThat(gauge("hikaricp.connections.active")).isEqualTo(POOL_SIZE);
        double timeoutsBefore = timeouts();

        long started = System.nanoTime();
        CompletableFuture<HttpResponse<String>> waiting =
                httpClient.sendAsync(reserveRequest(), HttpResponse.BodyHandlers.ofString());
        // 대기 스레드는 HikariPoolMXBean 실시간 값으로 확인. Micrometer 게이지는 HikariCP PoolStats 1초 캐시라
        // 획득 대기 1s 설정에서는 대기 구간을 놓칠 수 있음. 관측 창은 응답 완료 시점까지
        boolean pendingObserved =
                eventually(() -> threadsAwaitingConnection() >= 1, () -> !waiting.isDone(), Duration.ofSeconds(10));
        HttpResponse<String> response = waiting.get();
        Duration elapsed = Duration.ofNanos(System.nanoTime() - started);

        assertThat(pendingObserved).isTrue();
        assertThat(response.statusCode()).isEqualTo(500);
        assertThat(response.body()).contains("\"code\":\"INTERNAL_ERROR\"");
        assertThat(elapsed).isGreaterThanOrEqualTo(CONNECTION_TIMEOUT);
        assertThat(timeouts()).isGreaterThan(timeoutsBefore);
    }

    @Test
    void requestsSucceedAfterHoldIsReleased() throws Exception {
        holdConnections(POOL_SIZE, 60);

        HttpResponse<String> released =
                send(HttpRequest.newBuilder(uri(HOLD_PATH)).DELETE());

        assertThat(released.statusCode()).isEqualTo(204);
        assertThat(get(HOLD_PATH).body()).contains("\"active\":false");
        assertThat(gauge("hikaricp.connections.active")).isZero();
        assertThat(send(reserveRequest()).statusCode()).isEqualTo(201);
    }

    @Test
    void connectionsReturnWhenTtlExpires() throws Exception {
        holdConnections(POOL_SIZE, 1);

        boolean expired = eventually(
                () -> {
                    try {
                        return get(HOLD_PATH).body().contains("\"active\":false");
                    } catch (IOException | InterruptedException e) {
                        throw new IllegalStateException(e);
                    }
                },
                Duration.ofSeconds(5));

        assertThat(expired).isTrue();
        assertThat(send(reserveRequest()).statusCode()).isEqualTo(201);
    }

    @Test
    void rejectsMoreConnectionsThanPoolSize() throws Exception {
        HttpResponse<String> response = holdConnections(POOL_SIZE + 1, 60);

        assertThat(response.statusCode()).isEqualTo(400);
        assertThat(response.body()).contains("\"code\":\"INVALID_REQUEST\"");
        assertThat(get(HOLD_PATH).body()).contains("\"active\":false");
    }

    private HttpResponse<String> holdConnections(int connections, int ttlSeconds)
            throws IOException, InterruptedException {
        String body = "{\"connections\": %d, \"ttl_seconds\": %d}".formatted(connections, ttlSeconds);
        return send(HttpRequest.newBuilder(uri(HOLD_PATH))
                .header("Content-Type", "application/json")
                .PUT(HttpRequest.BodyPublishers.ofString(body)));
    }

    private HttpRequest reserveRequest() {
        String body = "{\"workspace_id\": \"%s\", \"run_id\": \"%s\", \"requested_tokens\": 10}"
                .formatted(workspace.value(), UUID.randomUUID());
        return HttpRequest.newBuilder(uri("/v1/quota-reservations"))
                .timeout(Duration.ofSeconds(10))
                .header("Content-Type", "application/json")
                .header("Idempotency-Key", UUID.randomUUID().toString())
                .POST(HttpRequest.BodyPublishers.ofString(body))
                .build();
    }

    private HttpResponse<String> get(String path) throws IOException, InterruptedException {
        return send(HttpRequest.newBuilder(uri(path)).GET());
    }

    private HttpResponse<String> send(HttpRequest.Builder builder) throws IOException, InterruptedException {
        return send(builder.timeout(Duration.ofSeconds(10)).build());
    }

    private HttpResponse<String> send(HttpRequest request) throws IOException, InterruptedException {
        return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
    }

    private URI uri(String path) {
        return URI.create("http://127.0.0.1:" + port + path);
    }

    private double gauge(String name) {
        return meterRegistry.get(name).tag("pool", "usage-db").gauge().value();
    }

    private double timeouts() {
        return meterRegistry
                .get("hikaricp.connections.timeout")
                .tag("pool", "usage-db")
                .counter()
                .count();
    }

    private int threadsAwaitingConnection() {
        try {
            return dataSource
                    .unwrap(HikariDataSource.class)
                    .getHikariPoolMXBean()
                    .getThreadsAwaitingConnection();
        } catch (java.sql.SQLException e) {
            throw new IllegalStateException(e);
        }
    }

    /** 실제 풀·스케줄러 상태 대기: 조건 충족까지 짧은 간격 재확인, 상한 초과 시 false. */
    private static boolean eventually(BooleanSupplier condition, Duration limit) throws InterruptedException {
        return eventually(condition, () -> true, limit);
    }

    /** 실제 풀·스케줄러 상태 대기: `stillRelevant`가 참인 동안 조건 재확인, 상한 초과 시 false. */
    private static boolean eventually(BooleanSupplier condition, BooleanSupplier stillRelevant, Duration limit)
            throws InterruptedException {
        long deadline = System.nanoTime() + limit.toNanos();
        while (System.nanoTime() < deadline && stillRelevant.getAsBoolean()) {
            if (condition.getAsBoolean()) {
                return true;
            }
            Thread.sleep(20);
        }
        return condition.getAsBoolean();
    }
}
