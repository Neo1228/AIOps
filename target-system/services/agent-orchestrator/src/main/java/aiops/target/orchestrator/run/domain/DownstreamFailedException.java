package aiops.target.orchestrator.run.domain;

import java.io.Serial;
import java.util.Objects;

/** 하위 호출 시스템 장애. 메시지는 증상만 기재, 하위 서비스 이름은 {@link #downstream()}으로만 전달. */
public final class DownstreamFailedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final Downstream downstream;
    private final DownstreamFailure failure;

    public DownstreamFailedException(
            Downstream downstream, DownstreamFailure failure, String symptom, Throwable cause) {
        super(symptom, cause);
        this.downstream = Objects.requireNonNull(downstream, "downstream must not be null");
        this.failure = Objects.requireNonNull(failure, "failure must not be null");
    }

    public DownstreamFailedException(Downstream downstream, DownstreamFailure failure, String symptom) {
        this(downstream, failure, symptom, null);
    }

    public Downstream downstream() {
        return downstream;
    }

    public DownstreamFailure failure() {
        return failure;
    }

    /** Run·Step 기록용 오류: timeout {@code UPSTREAM_TIMEOUT}, 그 밖 {@code UPSTREAM_UNAVAILABLE}. */
    public ErrorDetail toErrorDetail() {
        String code = failure == DownstreamFailure.TIMED_OUT
                ? ErrorDetail.UPSTREAM_TIMEOUT
                : ErrorDetail.UPSTREAM_UNAVAILABLE;
        return new ErrorDetail(code, getMessage());
    }
}
