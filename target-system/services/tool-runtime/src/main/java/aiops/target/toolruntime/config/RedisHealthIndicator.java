package aiops.target.toolruntime.config;

import aiops.target.toolruntime.execution.infrastructure.RedisIdempotencyCommands;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;

/** Redis ping 기반 health. 연결 실패 시 DOWN이지만 앱 기동은 유지. */
public final class RedisHealthIndicator implements HealthIndicator {

    private final RedisIdempotencyCommands commands;

    public RedisHealthIndicator(RedisIdempotencyCommands commands) {
        this.commands = commands;
    }

    @Override
    public Health health() {
        try {
            commands.ping();
            return Health.up().build();
        } catch (RuntimeException e) {
            return Health.down(e).build();
        }
    }
}
