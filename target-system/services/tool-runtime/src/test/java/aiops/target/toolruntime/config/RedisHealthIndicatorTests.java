package aiops.target.toolruntime.config;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.toolruntime.execution.infrastructure.RedisIdempotencyCommands;
import java.time.Duration;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.springframework.boot.health.contributor.Status;

class RedisHealthIndicatorTests {

    @Test
    void reportsUpWhenPingSucceeds() {
        assertThat(new RedisHealthIndicator(new HealthyCommands()).health().getStatus())
                .isEqualTo(Status.UP);
    }

    @Test
    void reportsDownWhenPingFails() {
        assertThat(new RedisHealthIndicator(new FailingCommands()).health().getStatus())
                .isEqualTo(Status.DOWN);
    }

    private static class HealthyCommands implements RedisIdempotencyCommands {
        @Override
        public Optional<String> claim(String key, String inProgress, Duration ttl) {
            return Optional.empty();
        }

        @Override
        public void set(String key, String value, Duration ttl) {}

        @Override
        public void delete(String key) {}

        @Override
        public void ping() {}
    }

    private static final class FailingCommands extends HealthyCommands {
        @Override
        public void ping() {
            throw new IllegalStateException("redis down");
        }
    }
}
