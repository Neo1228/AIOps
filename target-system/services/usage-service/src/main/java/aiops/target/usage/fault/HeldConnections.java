package aiops.target.usage.fault;

import java.time.Duration;
import java.time.Instant;
import java.util.Objects;

/**
 * 보유 중인 커넥션 점유 1건의 조회용 값.
 *
 * @param count 보유 커넥션 수
 * @param heldAt 점유 시작 시각
 * @param expiresAt TTL 만료 시각 (자동 반환 예정)
 */
public record HeldConnections(int count, Instant heldAt, Instant expiresAt) {

    public HeldConnections {
        Objects.requireNonNull(heldAt, "heldAt must not be null");
        Objects.requireNonNull(expiresAt, "expiresAt must not be null");
    }

    /** {@code now} 기준 만료까지 남은 시간. 만료 시각 경과 후(반환 작업 실행 전) 0. */
    public Duration remainingAt(Instant now) {
        Duration remaining = Duration.between(now, expiresAt);
        return remaining.isNegative() ? Duration.ZERO : remaining;
    }
}
