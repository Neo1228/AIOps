package aiops.target.llmgateway.invocation.domain;

import java.util.Objects;
import java.util.UUID;

/** 모델 호출 식별자. 제공자 호출 시도 하나. */
public record ModelInvocationId(UUID value) {

    public ModelInvocationId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
