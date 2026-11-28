package aiops.target.usage.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.ssm.SsmParameterStore;
import aiops.target.usage.fault.DbConnectionHold;
import aiops.target.usage.fault.FaultInjectionConfiguration;
import io.micrometer.core.instrument.MeterRegistry;
import java.net.URI;
import java.sql.SQLTransientConnectionException;
import java.time.Duration;
import java.util.Optional;
import java.util.UUID;
import java.util.function.BooleanSupplier;
import javax.sql.DataSource;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.annotation.DirtiesContext;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.model.ParameterType;

/**
 * SSM 파라미터 변경의 실행 중 HikariCP 풀 반영: Floci SSM(localhost:4566) + Compose PostgreSQL(usage DB) 대상.
 *
 * <p>실제 파라미터 {@code /aiops/target/usage-service/db-max-pool-size} 대신 테스트 전용 파라미터 사용 (실행 중 Compose 서비스 영향 없음). 주기
 * 조회 비활성 컨텍스트에서 조회 1회를 테스트가 직접 실행. 선행: {@code make up}.
 */
@SpringBootTest(
        properties = {
            "aiops.target.usage-service.db-max-pool-size=" + DbMaxPoolSizeRefreshIntegrationTests.INITIAL_POOL_SIZE,
            "spring.datasource.hikari.connection-timeout=1000",
            "aiops.target.usage-events.consumer.enabled=false",
            "aiops.target.parameter-store.enabled=false",
            "aiops.target.usage-service.expiry-sweep.interval=1h",
            FaultInjectionConfiguration.ENABLED_PROPERTY + "=true"
        })
@AutoConfigureMetrics
@DirtiesContext
class DbMaxPoolSizeRefreshIntegrationTests {

    static final int INITIAL_POOL_SIZE = 3;

    @Autowired
    DbConnectionPool pool;

    @Autowired
    DbConnectionHold hold;

    @Autowired
    MeterRegistry meterRegistry;

    @Autowired
    DataSource dataSource;

    private SsmClient ssm;
    private String parameterName;
    private DbMaxPoolSizeRefresher refresher;

    @BeforeEach
    void setUp() {
        ssm = SsmClient.builder()
                .region(Region.US_EAST_1)
                .endpointOverride(URI.create(Optional.ofNullable(System.getenv("AWS_ENDPOINT_URL"))
                        .filter(value -> !value.isBlank())
                        .orElse("http://localhost:4566")))
                .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create("test", "test")))
                .build();
        parameterName = "/aiops/test/usage-service-it-" + UUID.randomUUID() + "/db-max-pool-size";
        refresher = new DbMaxPoolSizeRefresher(new SsmParameterStore(ssm), parameterName, pool);
    }

    @AfterEach
    void tearDown() {
        hold.releaseConnections();
        ssm.deleteParameter(r -> r.name(parameterName));
        ssm.close();
    }

    @Test
    void parameterChangesResizeRunningPoolAndConnectionHoldLimit() throws Exception {
        assertThat(pool.maximumPoolSize()).isEqualTo(INITIAL_POOL_SIZE);
        assertThatThrownBy(() -> hold.holdConnections(5, Duration.ofSeconds(30)))
                .isInstanceOf(IllegalArgumentException.class);

        putParameter("5");
        refresher.refresh();

        assertThat(pool.maximumPoolSize()).isEqualTo(5);
        assertThat(eventually(() -> maxConnectionsGauge() == 5, Duration.ofSeconds(5)))
                .isTrue();
        assertThat(hold.holdConnections(5, Duration.ofSeconds(30)).count()).isEqualTo(5);
        assertThat(eventually(() -> activeConnectionsGauge() == 5, Duration.ofSeconds(5)))
                .isTrue();
        hold.releaseConnections();

        putParameter("51");
        refresher.refresh();

        assertThat(pool.maximumPoolSize()).isEqualTo(5);

        putParameter("2");
        refresher.refresh();

        assertThat(pool.maximumPoolSize()).isEqualTo(2);
        assertThat(pool.minimumIdle()).isLessThanOrEqualTo(2);
        assertThat(eventually(() -> maxConnectionsGauge() == 2, Duration.ofSeconds(5)))
                .isTrue();
        assertThatThrownBy(() -> hold.holdConnections(3, Duration.ofSeconds(30)))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessage("connections must be within 1..2");
        // 축소 실효: 상한 초과 유휴 커넥션 축출 → 열린 커넥션 수 ≤ 새 상한, 전부 점유 시 추가 대여 timeout
        assertThat(eventually(() -> totalConnectionsGauge() <= 2, Duration.ofSeconds(5)))
                .isTrue();
        assertThat(hold.holdConnections(2, Duration.ofSeconds(30)).count()).isEqualTo(2);
        assertThatThrownBy(() -> dataSource.getConnection().close())
                .isInstanceOf(SQLTransientConnectionException.class);
    }

    private void putParameter(String value) {
        ssm.putParameter(r ->
                r.name(parameterName).value(value).type(ParameterType.STRING).overwrite(true));
    }

    private double maxConnectionsGauge() {
        return meterRegistry
                .get("hikaricp.connections.max")
                .tag("pool", "usage-db")
                .gauge()
                .value();
    }

    private double totalConnectionsGauge() {
        return meterRegistry
                .get("hikaricp.connections")
                .tag("pool", "usage-db")
                .gauge()
                .value();
    }

    private double activeConnectionsGauge() {
        return meterRegistry
                .get("hikaricp.connections.active")
                .tag("pool", "usage-db")
                .gauge()
                .value();
    }

    /** 풀 통계 갱신(HikariCP 1s 주기) 대기: 조건 충족까지 짧은 간격 재확인, 상한 초과 시 false. */
    private static boolean eventually(BooleanSupplier condition, Duration limit) throws InterruptedException {
        long deadline = System.nanoTime() + limit.toNanos();
        while (System.nanoTime() < deadline) {
            if (condition.getAsBoolean()) {
                return true;
            }
            Thread.sleep(50);
        }
        return condition.getAsBoolean();
    }
}
