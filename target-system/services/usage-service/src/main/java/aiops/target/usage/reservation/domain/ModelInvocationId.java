package aiops.target.usage.reservation.domain;

import java.util.Objects;
import java.util.UUID;

/** 모델 호출 식별자 (llm-gateway 소유 리소스의 참조). */
public record ModelInvocationId(UUID value) {

    public ModelInvocationId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
