package aiops.target.shared.telemetry;

import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import java.util.Optional;

/**
 * 현재 스레드 trace context의 trace ID (W3C 32자 소문자 hex). 상태 이력 {@code trace_id} 컬럼, 오류 응답 {@code trace_id} 용도.
 *
 * <p>유효한 span 부재(계측 에이전트 미적용, 요청 밖 스레드) 시 빈 값.
 */
public final class CurrentTrace {

    private CurrentTrace() {}

    /** 현재 trace ID. 없으면 빈 값. */
    public static Optional<String> traceId() {
        SpanContext context = Span.current().getSpanContext();
        return context.isValid() ? Optional.of(context.getTraceId()) : Optional.empty();
    }

    /** 현재 trace ID 또는 null (JDBC 파라미터·JSON 필드 직접 전달용). */
    public static String traceIdOrNull() {
        return traceId().orElse(null);
    }
}
