package aiops.target.orchestrator.run.application;

import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.IdempotencyKey;
import java.util.Objects;
import java.util.Optional;

/**
 * Run 생성·실행 요청.
 *
 * @param request 요청 본문 (멱등 판정 대상)
 * @param idempotencyKey Idempotency-Key 헤더
 * @param traceparent 수신 traceparent (하위 호출에 그대로 전파). 없으면 빈 값
 */
public record CreateAgentRunCommand(
        AgentRunRequest request, IdempotencyKey idempotencyKey, Optional<String> traceparent) {

    public CreateAgentRunCommand {
        Objects.requireNonNull(request, "request must not be null");
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
        Objects.requireNonNull(traceparent, "traceparent must not be null");
    }
}
