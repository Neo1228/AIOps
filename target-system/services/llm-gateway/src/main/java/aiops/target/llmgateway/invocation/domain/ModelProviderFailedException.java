package aiops.target.llmgateway.invocation.domain;

import java.io.Serial;
import java.util.Objects;

/** 제공자 호출 실패. 시스템 장애(UPSTREAM_TIMEOUT, UPSTREAM_UNAVAILABLE). 메시지는 증상만 기재. */
public final class ModelProviderFailedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final ProviderFailure failure;

    public ModelProviderFailedException(ProviderFailure failure, String symptom, Throwable cause) {
        super(symptom, cause);
        this.failure = Objects.requireNonNull(failure, "failure must not be null");
    }

    public ModelProviderFailedException(ProviderFailure failure, String symptom) {
        this(failure, symptom, null);
    }

    public ProviderFailure failure() {
        return failure;
    }
}
