package aiops.target.llmgateway.invocation.application;

import aiops.target.llmgateway.invocation.domain.AgentRunId;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ReservationId;
import aiops.target.llmgateway.invocation.domain.WorkspaceId;
import java.util.Objects;

/** 모델 호출 요청. 멱등 판정 대상 본문: 모든 필드 (값 비교). */
public record InvokeModelCommand(
        WorkspaceId workspaceId, AgentRunId runId, ReservationId reservationId, ModelPrompt prompt) {

    public InvokeModelCommand {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(reservationId, "reservationId must not be null");
        Objects.requireNonNull(prompt, "prompt must not be null");
    }
}
