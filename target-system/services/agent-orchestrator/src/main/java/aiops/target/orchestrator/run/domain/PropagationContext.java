package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.Optional;

/**
 * 하위 호출에 전파하는 요청 맥락: W3C {@code traceparent}(수신 값 그대로), {@code baggage}의 {@code workspace_id}.
 *
 * @param traceparent 수신 traceparent. 없으면 빈 값
 * @param workspaceId baggage 전파 워크스페이스
 */
public record PropagationContext(Optional<String> traceparent, WorkspaceId workspaceId) {

    public PropagationContext {
        Objects.requireNonNull(traceparent, "traceparent must not be null");
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
    }
}
