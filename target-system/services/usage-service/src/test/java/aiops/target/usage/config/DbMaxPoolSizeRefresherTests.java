package aiops.target.usage.config;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.shared.ssm.SsmParameterStore;
import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.zaxxer.hikari.HikariConfig;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
import org.slf4j.event.KeyValuePair;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.model.GetParameterRequest;
import software.amazon.awssdk.services.ssm.model.GetParameterResponse;
import software.amazon.awssdk.services.ssm.model.Parameter;
import software.amazon.awssdk.services.ssm.model.ParameterNotFoundException;

class DbMaxPoolSizeRefresherTests {

    private static final String PARAMETER = DbMaxPoolSizeRefresher.PARAMETER;

    private final InMemorySsmClient ssm = new InMemorySsmClient();
    private final HikariConfig hikari = fixedSizePool(10);
    private final DbMaxPoolSizeRefresher refresher =
            new DbMaxPoolSizeRefresher(new SsmParameterStore(ssm), PARAMETER, new DbConnectionPool(hikari, () -> {}));
    private final Logger logger = (Logger) LoggerFactory.getLogger(DbMaxPoolSizeRefresher.class);
    private final ListAppender<ILoggingEvent> logs = new ListAppender<>();

    @BeforeEach
    void setUp() {
        logs.start();
        logger.addAppender(logs);
    }

    @AfterEach
    void tearDown() {
        logger.detachAppender(logs);
    }

    @Test
    void raisesMaximumPoolSizeOfFixedSizePool() {
        ssm.put(PARAMETER, "16");

        refresher.refresh();

        assertThat(hikari.getMaximumPoolSize()).isEqualTo(16);
        assertThat(hikari.getMinimumIdle()).isEqualTo(16);
        ILoggingEvent applied = onlyEvent(Level.INFO);
        assertThat(keyValues(applied))
                .containsEntry("event", "db_max_pool_size_applied")
                .containsEntry("previous_db_max_pool_size", 10)
                .containsEntry("db_max_pool_size", 16);
    }

    @Test
    void lowersMinimumIdleWhenAboveNewMaximum() {
        ssm.put(PARAMETER, "4");

        refresher.refresh();

        assertThat(hikari.getMaximumPoolSize()).isEqualTo(4);
        assertThat(hikari.getMinimumIdle()).isEqualTo(4);
    }

    @Test
    void appliesRangeBoundaries() {
        ssm.put(PARAMETER, "1");
        refresher.refresh();
        assertThat(hikari.getMaximumPoolSize()).isEqualTo(1);

        ssm.put(PARAMETER, " 50 ");
        refresher.refresh();
        assertThat(hikari.getMaximumPoolSize()).isEqualTo(50);
    }

    @Test
    void unchangedValueLeavesPoolAndLogsNothing() {
        ssm.put(PARAMETER, "10");

        refresher.refresh();

        assertThat(hikari.getMaximumPoolSize()).isEqualTo(10);
        assertThat(logs.list).isEmpty();
    }

    @ParameterizedTest
    @ValueSource(strings = {"0", "51", "-3", "ten", "4.5", ""})
    void keepsCurrentSizeAndWarnsWhenValueIsInvalid(String value) {
        ssm.put(PARAMETER, value);

        refresher.refresh();

        assertThat(hikari.getMaximumPoolSize()).isEqualTo(10);
        assertThat(hikari.getMinimumIdle()).isEqualTo(10);
        assertThat(keyValues(onlyEvent(Level.WARN)))
                .containsEntry("event", "ssm_parameter_value_ignored")
                .containsEntry("error_code", "INVALID_PARAMETER_VALUE")
                .containsEntry("value", value)
                .containsEntry("db_max_pool_size", 10);
    }

    @Test
    void warnsOnceForRepeatedInvalidValue() {
        ssm.put(PARAMETER, "99");

        refresher.refresh();
        refresher.refresh();

        assertThat(logs.list).hasSize(1);

        ssm.put(PARAMETER, "12");
        refresher.refresh();
        ssm.put(PARAMETER, "99");
        refresher.refresh();

        assertThat(logs.list).extracting(ILoggingEvent::getLevel).containsExactly(Level.WARN, Level.INFO, Level.WARN);
    }

    @Test
    void keepsCurrentSizeWhenParameterIsMissing() {
        refresher.refresh();

        assertThat(hikari.getMaximumPoolSize()).isEqualTo(10);
        assertThat(logs.list).isEmpty();
    }

    /** 고정 크기 풀: 최소 유휴 수 = 최대 크기 (usage-service 기동 설정과 같은 형태). */
    private static HikariConfig fixedSizePool(int size) {
        HikariConfig config = new HikariConfig();
        config.setMaximumPoolSize(size);
        config.setMinimumIdle(size);
        return config;
    }

    private ILoggingEvent onlyEvent(Level level) {
        assertThat(logs.list).hasSize(1);
        ILoggingEvent event = logs.list.getFirst();
        assertThat(event.getLevel()).isEqualTo(level);
        return event;
    }

    private static Map<String, Object> keyValues(ILoggingEvent event) {
        Map<String, Object> values = new HashMap<>();
        List<KeyValuePair> pairs = Optional.ofNullable(event.getKeyValuePairs()).orElse(List.of());
        pairs.forEach(pair -> values.put(pair.key, pair.value));
        return values;
    }

    /** 테스트 대역: 메모리 맵 기반 SSM {@code GetParameter}. 부재 시 {@link ParameterNotFoundException}. */
    private static final class InMemorySsmClient implements SsmClient {

        private final Map<String, String> parameters = new HashMap<>();

        void put(String name, String value) {
            parameters.put(name, value);
        }

        @Override
        public GetParameterResponse getParameter(GetParameterRequest request) {
            String value = parameters.get(request.name());
            if (value == null) {
                throw ParameterNotFoundException.builder()
                        .message("parameter not found: " + request.name())
                        .build();
            }
            return GetParameterResponse.builder()
                    .parameter(Parameter.builder()
                            .name(request.name())
                            .value(value)
                            .build())
                    .build();
        }

        @Override
        public String serviceName() {
            return SERVICE_NAME;
        }

        @Override
        public void close() {}
    }
}
