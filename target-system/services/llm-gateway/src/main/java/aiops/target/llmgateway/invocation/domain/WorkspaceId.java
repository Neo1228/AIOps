package aiops.target.llmgateway.invocation.domain;

import java.util.Objects;
import java.util.UUID;

/** 워크스페이스 식별자. 쿼터·과금 단위인 고객 조직. */
public record WorkspaceId(UUID value) {

    public WorkspaceId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
