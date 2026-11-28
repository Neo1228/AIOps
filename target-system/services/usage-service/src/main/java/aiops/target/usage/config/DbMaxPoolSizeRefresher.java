package aiops.target.usage.config;

import aiops.target.shared.ssm.SsmParameterStore;
import java.util.Objects;
import java.util.OptionalInt;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * SSM {@code db-max-pool-size} 값을 실행 중 DB 커넥션 풀 최대 크기에 반영 (주기 조회, 주기 등록: {@link UsageServiceConfiguration}).
 *
 * <ul>
 *   <li>허용 범위 {@value #MIN_POOL_SIZE}~{@value #MAX_POOL_SIZE}. 정수 아님·범위 밖: 현재 값 유지, 경고 로그({@code error_code}
 *       {@value #INVALID_VALUE_CODE}). 같은 무효 값 반복 조회 시 경고 1회
 *   <li>조회 실패·파라미터 부재: 현재 값 유지 (경고 로그는 {@link SsmParameterStore})
 *   <li>현재 값과 다를 때만 반영, 반영 시 정보 로그 {@code db_max_pool_size_applied}
 * </ul>
 */
public final class DbMaxPoolSizeRefresher {

    /** usage-service DB 커넥션 풀 최대 크기 SSM 파라미터. */
    public static final String PARAMETER = "/aiops/target/usage-service/db-max-pool-size";

    static final int MIN_POOL_SIZE = 1;
    static final int MAX_POOL_SIZE = 50;
    static final String INVALID_VALUE_CODE = "INVALID_PARAMETER_VALUE";

    private static final Logger log = LoggerFactory.getLogger(DbMaxPoolSizeRefresher.class);

    private final SsmParameterStore parameterStore;
    private final String parameterName;
    private final DbConnectionPool pool;

    /** 마지막으로 경고한 무효 값 (같은 값 반복 경고 방지). 조회 스레드 1개 전제. */
    private volatile String lastIgnoredValue;

    /**
     * @param parameterName 조회 대상 SSM 파라미터 이름 (운영: {@link #PARAMETER})
     */
    public DbMaxPoolSizeRefresher(SsmParameterStore parameterStore, String parameterName, DbConnectionPool pool) {
        this.parameterStore = Objects.requireNonNull(parameterStore, "parameterStore must not be null");
        this.parameterName = Objects.requireNonNull(parameterName, "parameterName must not be null");
        this.pool = Objects.requireNonNull(pool, "pool must not be null");
    }

    /** 1회 조회·반영. 예외 미전파 (다음 주기 재시도). */
    public void refresh() {
        try {
            parameterStore
                    .findValue(parameterName)
                    .ifPresent(value -> parse(value).ifPresent(this::apply));
        } catch (RuntimeException e) {
            log.atWarn()
                    .setMessage("db max pool size refresh failed: {} ({})")
                    .addArgument(parameterName)
                    .addArgument(e.toString())
                    .addKeyValue("event", "db_max_pool_size_refresh_failed")
                    .addKeyValue("parameter", parameterName)
                    .addKeyValue("exception.type", e.getClass().getName())
                    .setCause(e)
                    .log();
        }
    }

    private OptionalInt parse(String value) {
        try {
            int size = Integer.parseInt(value.trim());
            if (size >= MIN_POOL_SIZE && size <= MAX_POOL_SIZE) {
                lastIgnoredValue = null;
                return OptionalInt.of(size);
            }
        } catch (NumberFormatException ignored) {
            // 아래 경고 로그로 기록
        }
        if (value.equals(lastIgnoredValue)) {
            return OptionalInt.empty();
        }
        lastIgnoredValue = value;
        log.atWarn()
                .setMessage("ssm parameter value ignored: {}={} (allowed: {}..{}, kept: {})")
                .addArgument(parameterName)
                .addArgument(value)
                .addArgument(MIN_POOL_SIZE)
                .addArgument(MAX_POOL_SIZE)
                .addArgument(pool.maximumPoolSize())
                .addKeyValue("event", "ssm_parameter_value_ignored")
                .addKeyValue("error_code", INVALID_VALUE_CODE)
                .addKeyValue("parameter", parameterName)
                .addKeyValue("value", value)
                .addKeyValue("db_max_pool_size", pool.maximumPoolSize())
                .log();
        return OptionalInt.empty();
    }

    private void apply(int size) {
        int previous = pool.maximumPoolSize();
        if (previous == size) {
            return;
        }
        int previousMinimumIdle = pool.minimumIdle();
        pool.resize(size);
        log.atInfo()
                .setMessage("db max pool size applied: {} -> {} (minimum idle: {} -> {})")
                .addArgument(previous)
                .addArgument(size)
                .addArgument(previousMinimumIdle)
                .addArgument(pool.minimumIdle())
                .addKeyValue("event", "db_max_pool_size_applied")
                .addKeyValue("parameter", parameterName)
                .addKeyValue("previous_db_max_pool_size", previous)
                .addKeyValue("db_max_pool_size", size)
                .addKeyValue("db_min_idle", pool.minimumIdle())
                .addKeyValue("source", "ssm")
                .log();
    }
}
