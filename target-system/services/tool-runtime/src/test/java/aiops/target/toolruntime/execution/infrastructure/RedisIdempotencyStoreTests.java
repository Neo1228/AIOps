package aiops.target.toolruntime.execution.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.toolruntime.execution.domain.IdempotencyRecord;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class RedisIdempotencyStoreTests {

    private static final Instant NOW = Instant.parse("2026-12-08T00:00:00Z");
    private final FakeRedis commands = new FakeRedis();
    private final JsonMapper mapper = JsonMapper.builder().build();
    private final RedisIdempotencyStore first =
            new RedisIdempotencyStore(commands, mapper, Duration.ofMinutes(10), "test:");
    private final RedisIdempotencyStore second =
            new RedisIdempotencyStore(commands, mapper, Duration.ofMinutes(10), "test:");

    @Test
    void sharesClaimAcrossStoreInstances() {
        ToolExecutionRequest request = request("call-1");

        assertThat(first.claim(key(), request, NOW)).isEmpty();
        Optional<IdempotencyRecord> secondClaim = second.claim(key(), request, NOW);

        assertThat(secondClaim).isPresent();
        assertThat(secondClaim.orElseThrow().request()).isEqualTo(request);
        assertThat(secondClaim.orElseThrow().execution()).isNull();
    }

    @Test
    void sharesCompletedResultAndReleasesKey() {
        IdempotencyKey key = key();
        ToolExecutionRequest request = request("call-1");
        first.claim(key, request, NOW);
        ToolExecution completed =
                ToolExecution.start(UUID.randomUUID(), request, NOW).complete(Map.of("result", 1), NOW);
        first.complete(key, request, completed, NOW);

        assertThat(second.claim(key, request, NOW).orElseThrow().completedExecution())
                .contains(completed);
        second.release(key);
        assertThat(first.claim(key, request, NOW)).isEmpty();
    }

    private static IdempotencyKey key() {
        return new IdempotencyKey("shared-key");
    }

    private static ToolExecutionRequest request(String callId) {
        return new ToolExecutionRequest(
                UUID.randomUUID(), UUID.randomUUID(), callId, new ToolName("calculator"), Map.of("expression", "1+1"));
    }

    private static final class FakeRedis implements RedisIdempotencyCommands {
        private final Map<String, String> values = new LinkedHashMap<>();

        @Override
        public synchronized Optional<String> claim(String key, String inProgress, Duration ttl) {
            String existing = values.putIfAbsent(key, inProgress);
            return Optional.ofNullable(existing);
        }

        @Override
        public synchronized void set(String key, String value, Duration ttl) {
            values.put(key, value);
        }

        @Override
        public synchronized void delete(String key) {
            values.remove(key);
        }

        @Override
        public void ping() {
            // fake
        }
    }
}
