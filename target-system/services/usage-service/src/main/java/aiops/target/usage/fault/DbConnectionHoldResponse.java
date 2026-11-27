package aiops.target.usage.fault;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.Optional;

/**
 * 커넥션 점유 주입 상태. 응답 형식은 llm-provider {@code /admin/faults}와 같은 {@code active} 기준.
 *
 * @param active 점유 중 여부 (커넥션 실제 보유 기준)
 * @param connections 보유 커넥션 수, 미점유 0
 * @param maxConnections 점유 상한 (풀 최대 크기)
 * @param remainingSeconds 자동 반환까지 남은 초, 미점유 0
 * @param expiresAt 자동 반환 예정 시각, 미점유 null
 */
public record DbConnectionHoldResponse(
        @JsonProperty("active") boolean active,
        @JsonProperty("connections") int connections,
        @JsonProperty("max_connections") int maxConnections,
        @JsonProperty("remaining_seconds") double remainingSeconds,
        @JsonProperty("expires_at") Instant expiresAt) {

    static DbConnectionHoldResponse from(DbConnectionHold hold) {
        Optional<HeldConnections> held = hold.findHeldConnections();
        if (held.isEmpty()) {
            return new DbConnectionHoldResponse(false, 0, hold.maxConnections(), 0.0, null);
        }
        HeldConnections current = held.get();
        double remaining = current.remainingAt(hold.now()).toMillis() / 1_000.0;
        return new DbConnectionHoldResponse(
                true, current.count(), hold.maxConnections(), remaining, current.expiresAt());
    }
}
