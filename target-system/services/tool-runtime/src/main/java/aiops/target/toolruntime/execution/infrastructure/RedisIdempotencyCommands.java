package aiops.target.toolruntime.execution.infrastructure;

import java.time.Duration;
import java.util.Optional;

/** Redis 멱등 기록 원자 연산 포트. Lettuce 의존을 테스트에서 분리한다. */
public interface RedisIdempotencyCommands {

    /** 키가 없으면 값을 선점하고 빈 값을, 있으면 기존 값을 반환한다. */
    Optional<String> claim(String key, String inProgress, Duration ttl);

    void set(String key, String value, Duration ttl);

    void delete(String key);

    /** 연결·응답 확인. health indicator용. */
    void ping();
}
