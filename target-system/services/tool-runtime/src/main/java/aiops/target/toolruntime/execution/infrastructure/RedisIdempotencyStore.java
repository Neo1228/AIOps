package aiops.target.toolruntime.execution.infrastructure;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.toolruntime.execution.domain.IdempotencyRecord;
import aiops.target.toolruntime.execution.domain.IdempotencyStore;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.ObjectMapper;

/** Redis 공유 멱등 기록. 여러 tool-runtime 인스턴스가 같은 키를 공유한다. */
public final class RedisIdempotencyStore implements IdempotencyStore {

    private final RedisIdempotencyCommands commands;
    private final ObjectMapper mapper;
    private final Duration ttl;
    private final String prefix;

    public RedisIdempotencyStore(RedisIdempotencyCommands commands, ObjectMapper mapper, Duration ttl, String prefix) {
        this.commands = commands;
        this.mapper = mapper;
        this.ttl = ttl;
        this.prefix = prefix;
    }

    @Override
    public Optional<IdempotencyRecord> claim(IdempotencyKey key, ToolExecutionRequest request, Instant now) {
        String redisKey = prefix + key.value();
        String inProgress = encode(IdempotencyRecord.inProgress(request));
        return commands.claim(redisKey, inProgress, ttl).map(this::decode);
    }

    @Override
    public void complete(IdempotencyKey key, ToolExecutionRequest request, ToolExecution execution, Instant now) {
        String redisKey = prefix + key.value();
        commands.set(redisKey, encode(new IdempotencyRecord(request, execution)), ttl);
    }

    @Override
    public void release(IdempotencyKey key) {
        commands.delete(prefix + key.value());
    }

    private String encode(IdempotencyRecord record) {
        try {
            return mapper.writeValueAsString(record);
        } catch (JacksonException e) {
            throw new IllegalStateException("idempotency record encoding failed", e);
        }
    }

    private IdempotencyRecord decode(String value) {
        try {
            return mapper.readValue(value, IdempotencyRecord.class);
        } catch (JacksonException e) {
            throw new IllegalStateException("idempotency record decoding failed", e);
        }
    }
}
