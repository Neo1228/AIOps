package aiops.target.shared.telemetry;

import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.propagation.TextMapGetter;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;

/**
 * 메시지 속성(SQS message attribute 등)의 W3C trace context. 발행 측: 현재 context → {@code traceparent} 값. 소비 측:
 * {@code traceparent} 값 → 부모 context (process span 부모 복원).
 *
 * <p>전파 형식은 W3C Trace Context 고정 (design-conventions §6 표준 헤더). 에이전트 설정의 전파기 목록과 무관.
 */
public final class MessageTraceContext {

    /** W3C trace context 속성 이름. HTTP 헤더 이름과 동일. */
    public static final String TRACEPARENT = "traceparent";

    private static final W3CTraceContextPropagator PROPAGATOR = W3CTraceContextPropagator.getInstance();

    private static final TextMapGetter<Map<String, String>> MAP_GETTER = new TextMapGetter<>() {
        @Override
        public String get(Map<String, String> carrier, String key) {
            return carrier == null ? null : carrier.get(key);
        }
    };

    private MessageTraceContext() {}

    /** 주어진 context의 span을 가리키는 {@code traceparent} 값. 유효한 span 부재 시 빈 값. */
    public static Optional<String> traceparent(Context context) {
        Map<String, String> carrier = new HashMap<>();
        PROPAGATOR.inject(context, carrier, (map, key, value) -> map.put(key, value));
        return Optional.ofNullable(carrier.get(TRACEPARENT));
    }

    /** {@code traceparent} 값에서 복원한 부모 context. 값 부재·형식 오류 시 {@link Context#root()}. */
    public static Context extract(Optional<String> traceparent) {
        return traceparent
                .map(value -> PROPAGATOR.extract(Context.root(), Map.of(TRACEPARENT, value), MAP_GETTER))
                .orElseGet(Context::root);
    }
}
