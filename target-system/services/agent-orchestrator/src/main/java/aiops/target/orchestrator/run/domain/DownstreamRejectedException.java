package aiops.target.orchestrator.run.domain;

import java.io.Serial;
import java.util.Objects;

/** 하위 서비스 정책 거절 응답(4xx ProblemDetail). 거절 코드 그대로 보유 (예: {@code QUOTA_EXCEEDED}). */
public final class DownstreamRejectedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final Downstream downstream;
    private final String code;
    private final int httpStatus;

    public DownstreamRejectedException(Downstream downstream, String code, int httpStatus, String detail) {
        super(detail);
        this.downstream = Objects.requireNonNull(downstream, "downstream must not be null");
        this.code = Objects.requireNonNull(code, "code must not be null");
        this.httpStatus = httpStatus;
    }

    public Downstream downstream() {
        return downstream;
    }

    /** 하위 응답 ProblemDetail {@code code}. */
    public String code() {
        return code;
    }

    /** 하위 응답 HTTP 상태 (로그 기록용). */
    public int httpStatus() {
        return httpStatus;
    }

    public ErrorDetail toErrorDetail() {
        return new ErrorDetail(code, getMessage());
    }
}
