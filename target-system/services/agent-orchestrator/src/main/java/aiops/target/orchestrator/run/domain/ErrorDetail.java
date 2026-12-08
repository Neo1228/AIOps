package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.regex.Pattern;

/**
 * Run·Step에 기록하는 오류 (계약 {@code ErrorDetail}). DB·로그 키 {@code error_code}.
 *
 * @param code UPPER_SNAKE 오류 코드, 63자 이하 (contracts/http/common.yaml {@code ErrorCode})
 * @param message 증상 요약. 원인 추측·하위 서비스 이름 금지
 */
public record ErrorDetail(String code, String message) {

    public static final String UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT";
    public static final String UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE";
    public static final String INTERNAL_ERROR = "INTERNAL_ERROR";
    public static final String OUTCOME_UNRESOLVED = "OUTCOME_UNRESOLVED";
    public static final String QUOTA_EXCEEDED = "QUOTA_EXCEEDED";
    public static final String WORKSPACE_NOT_FOUND = "WORKSPACE_NOT_FOUND";
    public static final String TOOL_NOT_FOUND = "TOOL_NOT_FOUND";
    public static final String TOOL_SELECTION_REJECTED = "TOOL_SELECTION_REJECTED";

    private static final Pattern CODE_FORMAT = Pattern.compile("[A-Z][A-Z0-9_]+[A-Z0-9]");
    private static final int CODE_MAX_LENGTH = 63;

    public ErrorDetail {
        Objects.requireNonNull(code, "code must not be null");
        Objects.requireNonNull(message, "message must not be null");
        if (code.length() > CODE_MAX_LENGTH || !CODE_FORMAT.matcher(code).matches()) {
            throw new IllegalArgumentException("code must be UPPER_SNAKE, max 63 chars: " + code);
        }
    }
}
