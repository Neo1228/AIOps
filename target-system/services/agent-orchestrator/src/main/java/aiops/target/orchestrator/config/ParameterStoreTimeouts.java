package aiops.target.orchestrator.config;

import aiops.target.orchestrator.run.infrastructure.SsmParameterStore;
import java.time.Duration;
import java.util.Optional;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.convert.DurationStyle;

/**
 * 시작 시 SSM {@code /aiops/target/agent-orchestrator/<key>} 시간 값 조회. 실패·부재·해석 불가 시 설정 대체값. 값 변경 반영은 재시작 필요
 * (ADR-0008).
 */
final class ParameterStoreTimeouts {

    static final String PREFIX = "/aiops/target/agent-orchestrator/";

    private static final Logger log = LoggerFactory.getLogger(ParameterStoreTimeouts.class);
    private static final Pattern UNITLESS_NUMBER = Pattern.compile("[-+]?\\d+");

    private final Optional<SsmParameterStore> parameterStore;

    ParameterStoreTimeouts(Optional<SsmParameterStore> parameterStore) {
        this.parameterStore = parameterStore;
    }

    /**
     * @param key 파라미터 이름의 마지막 부분 (예: {@code llm-gateway-read-timeout})
     * @param fallback 설정 대체값
     */
    Duration resolve(String key, Duration fallback) {
        String name = PREFIX + key;
        Optional<Duration> fromParameterStore =
                parameterStore.flatMap(store -> store.findValue(name)).flatMap(value -> parse(name, value));
        Duration applied = fromParameterStore.orElse(fallback);
        String source = fromParameterStore.isPresent() ? "ssm" : "application-property";
        log.atInfo()
                .setMessage("timeout applied: {}={} (source: {})")
                .addArgument(name)
                .addArgument(applied)
                .addArgument(source)
                .addKeyValue("event", "timeout_applied")
                .addKeyValue("parameter", name)
                .addKeyValue("timeout_ms", applied.toMillis())
                .addKeyValue("source", source)
                .log();
        return applied;
    }

    /**
     * 단위 있는 값({@code 10s}, {@code 50ms}), ISO-8601({@code PT10S}). 단위 없는 숫자(ms 해석 위험)·0 이하·해석 불가 값은 빈 값.
     */
    static Optional<Duration> parse(String name, String value) {
        try {
            String trimmed = value.trim();
            if (UNITLESS_NUMBER.matcher(trimmed).matches()) {
                throw new IllegalArgumentException("timeout must have a unit");
            }
            Duration parsed = DurationStyle.detectAndParse(trimmed);
            if (parsed.isNegative() || parsed.isZero()) {
                throw new IllegalArgumentException("timeout must be positive");
            }
            return Optional.of(parsed);
        } catch (IllegalArgumentException e) {
            log.atWarn()
                    .setMessage("ssm parameter value ignored: {}={}")
                    .addArgument(name)
                    .addArgument(value)
                    .addKeyValue("event", "ssm_parameter_value_ignored")
                    .addKeyValue("parameter", name)
                    .addKeyValue("value", value)
                    .log();
            return Optional.empty();
        }
    }
}
