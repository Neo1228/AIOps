package aiops.usage.reservation.application;

import aiops.usage.quota.domain.TokenCount;
import aiops.usage.quota.domain.WorkspaceId;
import aiops.usage.reservation.domain.AgentRunId;
import aiops.usage.reservation.domain.IdempotencyKey;
import java.util.Objects;

/** 쿼터 예약 요청. 멱등 판정 대상 본문: workspaceId, runId, requestedTokens. */
public record ReserveQuotaCommand(
        WorkspaceId workspaceId, AgentRunId runId, TokenCount requestedTokens, IdempotencyKey idempotencyKey) {

    public ReserveQuotaCommand {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(requestedTokens, "requestedTokens must not be null");
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
    }
}
