package aiops.target.toolruntime.execution.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.toolruntime.execution.domain.IdempotencyKey;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class BoundedMemoryIdempotencyRecordsTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    private final BoundedMemoryIdempotencyRecords records =
            new BoundedMemoryIdempotencyRecords(2, Duration.ofMinutes(1));
    private final ToolExecutionRequest request =
            new ToolExecutionRequest(UUID.randomUUID(), UUID.randomUUID(), "call_1", new ToolName("echo"), Map.of());

    @Test
    void firstClaimWinsAndLaterClaimsSeeRecord() {
        IdempotencyKey key = new IdempotencyKey("k1");

        assertThat(records.claim(key, request, NOW)).isEmpty();
        assertThat(records.claim(key, request, NOW)).hasValueSatisfying(record -> {
            assertThat(record.request()).isEqualTo(request);
            assertThat(record.completedExecution()).isEmpty();
        });
    }

    @Test
    void storesCompletedExecution() {
        IdempotencyKey key = new IdempotencyKey("k1");
        records.claim(key, request, NOW);
        ToolExecution completed =
                ToolExecution.start(UUID.randomUUID(), request, NOW).complete(Map.of("a", 1), NOW);

        records.complete(key, completed, NOW);

        assertThat(records.claim(key, request, NOW).flatMap(r -> r.completedExecution()))
                .contains(completed);
    }

    @Test
    void expiresRecordsAfterTtl() {
        IdempotencyKey key = new IdempotencyKey("k1");
        records.claim(key, request, NOW);

        assertThat(records.claim(key, request, NOW.plusSeconds(59))).isPresent();
        assertThat(records.claim(key, request, NOW.plusSeconds(60))).isEmpty();
    }

    @Test
    void evictsOldestRecordBeyondCapacity() {
        records.claim(new IdempotencyKey("k1"), request, NOW);
        records.claim(new IdempotencyKey("k2"), request, NOW);
        records.claim(new IdempotencyKey("k3"), request, NOW);

        assertThat(records.size()).isEqualTo(2);
        assertThat(records.claim(new IdempotencyKey("k1"), request, NOW)).isEmpty();
    }

    @Test
    void releaseFreesKey() {
        IdempotencyKey key = new IdempotencyKey("k1");
        records.claim(key, request, NOW);

        records.release(key);

        assertThat(records.claim(key, request, NOW)).isEmpty();
    }
}
