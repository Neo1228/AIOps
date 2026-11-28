package aiops.target.usage.fault;

import java.sql.Connection;
import java.sql.SQLException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.concurrent.Future;
import java.util.function.IntSupplier;
import javax.sql.DataSource;
import org.springframework.jdbc.CannotGetJdbcConnectionException;

/**
 * 장애 주입 메커니즘 {@code db.connection-hold}: DB 커넥션 풀에서 커넥션 N개를 빌려 트랜잭션 없이 보유, 풀의 나머지 요청은 커넥션 대기.
 *
 * <ul>
 *   <li>점유 상한 = 요청 시점의 풀 최대 크기 (실행 중 크기 변경 반영)
 *   <li>TTL 필수(1s~{@link #MAX_TTL}). 반환 시점: TTL 만료(예약 작업), {@link #releaseConnections()}, {@link #close()}(애플리케이션 종료)
 *   <li>점유 1건만 유지: 새 점유 요청은 기존 점유를 먼저 반환한 뒤 획득
 *   <li>획득은 전부 또는 없음: 일부 획득 후 실패 시 획득분 반환 후 예외. 획득 대기 상한 = 풀 connectionTimeout
 *   <li>로그·지표 미기록 (관측 데이터의 주입 흔적 방지, AGENTS.md R4). 효과는 풀 지표·요청 지연으로만 관측
 * </ul>
 */
public final class DbConnectionHold implements AutoCloseable {

    /** TTL 상한. llm-provider 장애 주입 상한과 동일. */
    public static final Duration MAX_TTL = Duration.ofSeconds(1_800);

    private final DataSource dataSource;
    private final IntSupplier maxConnections;
    private final Clock clock;
    private final ExpiryScheduler expiryScheduler;
    private final Object lock = new Object();

    /** 현재 점유. 쓰기는 {@code lock} 안에서만, 조회는 잠금 없이 (획득 대기 중에도 조회 응답). */
    private volatile ActiveHold active;

    /**
     * @param dataSource 커넥션 풀
     * @param maxConnections 점유 상한 = 풀 현재 최대 크기 (요청마다 조회)
     * @param clock 점유·만료 시각 기준
     * @param expiryScheduler TTL 만료 반환 작업 예약
     */
    public DbConnectionHold(
            DataSource dataSource, IntSupplier maxConnections, Clock clock, ExpiryScheduler expiryScheduler) {
        this.dataSource = Objects.requireNonNull(dataSource, "dataSource must not be null");
        this.maxConnections = Objects.requireNonNull(maxConnections, "maxConnections must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.expiryScheduler = Objects.requireNonNull(expiryScheduler, "expiryScheduler must not be null");
    }

    /** 점유 상한 (풀 현재 최대 크기). */
    public int maxConnections() {
        return maxConnections.getAsInt();
    }

    /** 현재 시각. 남은 시간 계산 기준. */
    public Instant now() {
        return clock.instant();
    }

    /**
     * 커넥션 {@code count}개를 {@code ttl} 동안 점유. 기존 점유는 먼저 반환.
     *
     * @throws IllegalArgumentException {@code count}가 1~풀 현재 최대 크기 밖, {@code ttl}이 1s~{@link #MAX_TTL} 밖
     * @throws CannotGetJdbcConnectionException 커넥션 획득 실패 (획득분은 반환 완료, 점유 없음)
     */
    public HeldConnections holdConnections(int count, Duration ttl) {
        Objects.requireNonNull(ttl, "ttl must not be null");
        int max = maxConnections();
        if (count < 1 || count > max) {
            throw new IllegalArgumentException("connections must be within 1.." + max);
        }
        if (ttl.compareTo(Duration.ofSeconds(1)) < 0 || ttl.compareTo(MAX_TTL) > 0) {
            throw new IllegalArgumentException("ttl must be within 1s.." + MAX_TTL.toSeconds() + "s");
        }
        synchronized (lock) {
            releaseActive();
            List<Connection> connections = acquire(count);
            Instant heldAt = clock.instant();
            HeldConnections held = new HeldConnections(count, heldAt, heldAt.plus(ttl));
            Future<?> expiry = expiryScheduler.schedule(() -> releaseExpired(held), ttl);
            active = new ActiveHold(held, connections, expiry);
            return held;
        }
    }

    /** 현재 점유 조회. 만료 시각 경과 후에도 반환 작업 완료 전까지는 점유 중 (실제 보유 상태 기준). */
    public Optional<HeldConnections> findHeldConnections() {
        ActiveHold current = active;
        return current == null ? Optional.empty() : Optional.of(current.held());
    }

    /** 점유 해제: 보유 커넥션 반환, 만료 작업 취소. 점유 없음이면 변화 없음. */
    public void releaseConnections() {
        synchronized (lock) {
            releaseActive();
        }
    }

    /** 애플리케이션 종료 시 보유 커넥션 반환 (Spring 컨텍스트 종료 = JVM shutdown hook 경유). */
    @Override
    public void close() {
        releaseConnections();
    }

    /** TTL 만료 작업. 그 사이 교체·해제된 점유면 변화 없음. */
    private void releaseExpired(HeldConnections expired) {
        synchronized (lock) {
            ActiveHold current = active;
            if (current != null && current.held() == expired) {
                releaseActive();
            }
        }
    }

    private void releaseActive() {
        ActiveHold current = active;
        if (current == null) {
            return;
        }
        active = null;
        current.expiry().cancel(false);
        closeAll(current.connections());
    }

    private List<Connection> acquire(int count) {
        List<Connection> connections = new ArrayList<>(count);
        try {
            for (int i = 0; i < count; i++) {
                connections.add(dataSource.getConnection());
            }
            return List.copyOf(connections);
        } catch (SQLException e) {
            closeAll(connections);
            throw new CannotGetJdbcConnectionException(
                    "acquired " + connections.size() + " of " + count + " connections", e);
        }
    }

    private static void closeAll(List<Connection> connections) {
        for (Connection connection : connections) {
            try {
                connection.close();
            } catch (SQLException ignored) {
                // 반환 실패 커넥션은 풀이 폐기·재생성. 주입 흔적을 남기지 않도록 로그 미기록
            }
        }
    }

    private record ActiveHold(HeldConnections held, List<Connection> connections, Future<?> expiry) {}
}
