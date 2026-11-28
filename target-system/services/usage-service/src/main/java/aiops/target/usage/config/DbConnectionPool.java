package aiops.target.usage.config;

import com.zaxxer.hikari.HikariConfigMXBean;
import com.zaxxer.hikari.HikariDataSource;
import com.zaxxer.hikari.HikariPoolMXBean;
import java.sql.SQLException;
import java.util.Objects;
import javax.sql.DataSource;

/**
 * usage-service DB 커넥션 풀(HikariCP {@code usage-db}) 최대 크기 조회·실행 중 변경.
 *
 * <p>변경 경로: {@link HikariConfigMXBean} (HikariCP가 실행 중 변경을 허용하는 속성). 확대: 새 커넥션은 요청 시 상한까지 생성. 축소: 유휴 커넥션
 * 즉시 축출({@link HikariPoolMXBean#softEvictConnections()}), 사용 중 커넥션은 반환 시 종료. 축출 없이는 상한을 넘는 유휴 커넥션이 유휴 시간
 * 만료(기본 10분)까지 대여 가능 → 축소 실효 없음 (실측: 최대 6 설정 후에도 열린 커넥션 10개 유지, r-20261128-ef77). 지표
 * {@code hikaricp.connections.max}는 이 값을 반영 (HikariCP 풀 통계 갱신 주기 1s).
 *
 * <p>최소 유휴 수({@code minimumIdle}): 기동 설정이 고정 크기 풀(미설정 = 최대 크기와 같음, HikariCP 권장 기본)이면 새 최대 크기와 같이 이동. 별도
 * 값이면 {@code min(기동 시 값, 새 최대)} (축소 후 재확대 시 기동 값 복원).
 */
public final class DbConnectionPool {

    private final HikariConfigMXBean config;

    /** 유휴 커넥션 축출 (풀 시작 전이면 무동작). */
    private final Runnable idleConnectionEviction;

    /** 기동 설정 최소 유휴 수. 고정 크기 풀이면 음수. */
    private final int configuredMinimumIdle;

    public DbConnectionPool(HikariConfigMXBean config, Runnable idleConnectionEviction) {
        this.config = Objects.requireNonNull(config, "config must not be null");
        this.idleConnectionEviction =
                Objects.requireNonNull(idleConnectionEviction, "idleConnectionEviction must not be null");
        int minimumIdle = config.getMinimumIdle();
        // 미설정(-1, 풀 시작 전) 또는 최대 크기와 같음 → 고정 크기 풀
        this.configuredMinimumIdle = minimumIdle < 0 || minimumIdle >= config.getMaximumPoolSize() ? -1 : minimumIdle;
    }

    /** Spring DataSource에서 HikariCP 설정 MXBean 추출. HikariCP 외 DataSource면 기동 실패. */
    public static DbConnectionPool of(DataSource dataSource) {
        try {
            HikariDataSource hikari = dataSource.unwrap(HikariDataSource.class);
            return new DbConnectionPool(hikari.getHikariConfigMXBean(), () -> {
                HikariPoolMXBean pool = hikari.getHikariPoolMXBean();
                if (pool != null) {
                    pool.softEvictConnections();
                }
            });
        } catch (SQLException e) {
            throw new IllegalStateException("usage-service DataSource is not a HikariCP pool", e);
        }
    }

    /** 현재 최대 크기. */
    public int maximumPoolSize() {
        return config.getMaximumPoolSize();
    }

    /** 현재 최소 유휴 커넥션 수. 풀 시작 전 미설정이면 음수. */
    public int minimumIdle() {
        return config.getMinimumIdle();
    }

    /**
     * 최대 크기와 최소 유휴 수 변경 (클래스 설명의 규칙). {@code minimumIdle <= maximumPoolSize} 유지 순서로 적용. 축소 시 유휴 커넥션 축출.
     *
     * @throws IllegalArgumentException {@code maximumPoolSize < 1}
     */
    public synchronized void resize(int maximumPoolSize) {
        if (maximumPoolSize < 1) {
            throw new IllegalArgumentException("maximumPoolSize must be at least 1");
        }
        int minimumIdle =
                configuredMinimumIdle < 0 ? maximumPoolSize : Math.min(configuredMinimumIdle, maximumPoolSize);
        if (maximumPoolSize < config.getMaximumPoolSize()) {
            config.setMinimumIdle(minimumIdle);
            config.setMaximumPoolSize(maximumPoolSize);
            idleConnectionEviction.run();
        } else {
            config.setMaximumPoolSize(maximumPoolSize);
            config.setMinimumIdle(minimumIdle);
        }
    }
}
