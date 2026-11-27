package aiops.target.shared.ssm;

import java.time.Duration;
import java.util.Optional;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.convert.DurationStyle;

/**
 * SSM 시간 설정 해석: 조회 값 → 파싱 → 대체값, 적용 결과 로그. 값 변경 반영은 재시작 필요 (ADR-0006, ADR-0008).
 *
 * <p>단위 있는 값({@code 10s}, {@code 50ms}), ISO-8601({@code PT10S})만 받는다. 단위 없는 숫자(ms 해석 위험)·0 이하·해석 불가 값은 빈 값
 * 취급하고 대체값을 쓴다.
 */
public final class SsmTimeouts {

    private static final Logger log = LoggerFactory.getLogger(SsmTimeouts.class);
    private static final Pattern UNITLESS_NUMBER = Pattern.compile("[-+]?\\d+");

    private SsmTimeouts() {}

    /**
     * @param parameterName 로그에 남길 SSM 파라미터 이름
     * @param fallback 설정 대체값 (application 설정)
     * @param rawValue SSM에서 조회한 값. 조회 비활성·부재·실패면 빈 값
     */
    public static Duration resolve(String parameterName, Duration fallback, Optional<String> rawValue) {
        Optional<Duration> fromParameterStore = rawValue.flatMap(value -> parse(parameterName, value));
        Duration applied = fromParameterStore.orElse(fallback);
        String source = fromParameterStore.isPresent() ? "ssm" : "application-property";
        log.atInfo()
                .setMessage("timeout applied: {}={} (source: {})")
                .addArgument(parameterName)
                .addArgument(applied)
                .addArgument(source)
                .addKeyValue("event", "timeout_applied")
                .addKeyValue("parameter", parameterName)
                .addKeyValue("timeout_ms", applied.toMillis())
                .addKeyValue("source", source)
                .log();
        return applied;
    }

    /** 값 해석. 해석 불가 값은 경고 로그 후 빈 값. */
    public static Optional<Duration> parse(String parameterName, String value) {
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
                    .addArgument(parameterName)
                    .addArgument(value)
                    .addKeyValue("event", "ssm_parameter_value_ignored")
                    .addKeyValue("parameter", parameterName)
                    .addKeyValue("value", value)
                    .log();
            return Optional.empty();
        }
    }
}
