package aiops.target.shared.web;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.Objects;
import java.util.regex.Pattern;

/**
 * 모든 서비스 공통 오류 응답 본문. RFC 9457 Problem Details + 확장 멤버, 미디어 타입 {@link #CONTENT_TYPE}.
 *
 * <p>오류 응답 형식의 유일한 정의 위치. 계약: contracts/http/common.yaml {@code ProblemDetail}. 확장 멤버 JSON 이름은 snake_case.
 *
 * @param type 오류 종류 URI. Phase 0은 {@link #ABOUT_BLANK}
 * @param title 오류 종류 요약. type이 about:blank이면 HTTP 상태 문구
 * @param status HTTP 상태 코드 (400~599)
 * @param detail 이번 발생 건 증상. 원인 추측 금지. 없으면 null
 * @param instance 관련 리소스 URI 참조. 없으면 null
 * @param code UPPER_SNAKE 오류 코드, 63자 이하. 한 번 정하면 변경 금지
 * @param category 오류 분류
 * @param requestId 요청 식별자 (X-Request-Id). 없으면 null
 * @param traceId W3C trace ID. 없으면 null
 */
@JsonInclude(JsonInclude.Include.NON_NULL)
public record ProblemDetail(
        @JsonProperty("type") String type,
        @JsonProperty("title") String title,
        @JsonProperty("status") int status,
        @JsonProperty("detail") String detail,
        @JsonProperty("instance") String instance,
        @JsonProperty("code") String code,
        @JsonProperty("category") ErrorCategory category,
        @JsonProperty("request_id") String requestId,
        @JsonProperty("trace_id") String traceId) {

    /** RFC 9457 기본 type. HTTP 상태 외 추가 의미 없음. */
    public static final String ABOUT_BLANK = "about:blank";

    /** 오류 응답 미디어 타입 (application/problem+json). */
    public static final String CONTENT_TYPE = "application/problem+json";

    private static final Pattern CODE_FORMAT = Pattern.compile("[A-Z][A-Z0-9_]+[A-Z0-9]");
    private static final int CODE_MAX_LENGTH = 63;

    public ProblemDetail {
        Objects.requireNonNull(type, "type must not be null");
        Objects.requireNonNull(title, "title must not be null");
        Objects.requireNonNull(code, "code must not be null");
        Objects.requireNonNull(category, "category must not be null");
        if (status < 400 || status > 599) {
            throw new IllegalArgumentException("status must be 400..599: " + status);
        }
        if (code.length() > CODE_MAX_LENGTH || !CODE_FORMAT.matcher(code).matches()) {
            throw new IllegalArgumentException("code must be UPPER_SNAKE, max 63 chars: " + code);
        }
    }
}
