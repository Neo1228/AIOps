package aiops.target.toolruntime.execution.infrastructure;

import io.lettuce.core.RedisClient;
import io.lettuce.core.ScriptOutputType;
import io.lettuce.core.SetArgs;
import io.lettuce.core.api.StatefulRedisConnection;
import io.lettuce.core.api.sync.RedisCommands;
import java.time.Duration;
import java.util.Optional;

/** Lettuce 기반 Redis 멱등 원자 연산. Lua로 GET-SET을 한 번에 수행한다. */
public final class LettuceRedisIdempotencyCommands implements RedisIdempotencyCommands, AutoCloseable {

    private static final String CLAIM_SCRIPT = """
            local existing = redis.call('GET', KEYS[1])
            if existing then
              return existing
            end
            redis.call('SET', KEYS[1], ARGV[1], 'PX', ARGV[2])
            return nil
            """;

    private final RedisClient client;
    private StatefulRedisConnection<String, String> connection;
    private RedisCommands<String, String> commands;

    public LettuceRedisIdempotencyCommands(String redisUri) {
        this.client = RedisClient.create(redisUri);
    }

    @Override
    public Optional<String> claim(String key, String inProgress, Duration ttl) {
        Object result = commands()
                .eval(
                        CLAIM_SCRIPT,
                        ScriptOutputType.VALUE,
                        new String[] {key},
                        inProgress,
                        Long.toString(ttl.toMillis()));
        return Optional.ofNullable(result == null ? null : result.toString());
    }

    @Override
    public void set(String key, String value, Duration ttl) {
        commands().set(key, value, SetArgs.Builder.px(ttl.toMillis()));
    }

    @Override
    public void delete(String key) {
        commands().del(key);
    }

    @Override
    public void ping() {
        commands().ping();
    }

    private synchronized RedisCommands<String, String> commands() {
        if (commands == null) {
            connection = client.connect();
            commands = connection.sync();
        }
        return commands;
    }

    @Override
    public synchronized void close() {
        if (connection != null) {
            connection.close();
        }
        client.shutdown();
    }
}
