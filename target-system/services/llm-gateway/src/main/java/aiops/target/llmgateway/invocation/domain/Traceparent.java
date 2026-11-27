package aiops.target.llmgateway.invocation.domain;

import java.util.Objects;
import java.util.regex.Pattern;

/** W3C Trace Context {@code traceparent} 헤더 값. 하위 HTTP 호출 헤더와 SQS 메시지 속성으로 전파. */
public record Traceparent(String value) {

    /** contracts/http/common.yaml {@code Traceparent} 형식. */
    public static final String FORMAT = "^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$";

    private static final Pattern PATTERN = Pattern.compile(FORMAT);

    public Traceparent {
        Objects.requireNonNull(value, "value must not be null");
        if (!PATTERN.matcher(value).matches()) {
            throw new IllegalArgumentException("traceparent must match " + FORMAT);
        }
    }

    @Override
    public String toString() {
        return value;
    }
}
