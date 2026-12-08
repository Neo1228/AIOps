package aiops.target.toolruntime.execution.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class LettuceRedisSentinelUriTests {

    @Test
    void acceptsSentinelUriWithoutConnecting() {
        try (LettuceRedisIdempotencyCommands commands = new LettuceRedisIdempotencyCommands(
                "redis-sentinel://sentinel-1:26379,sentinel-2:26379,sentinel-3:26379/0#mymaster")) {
            assertThat(commands).isNotNull();
        }
    }
}
