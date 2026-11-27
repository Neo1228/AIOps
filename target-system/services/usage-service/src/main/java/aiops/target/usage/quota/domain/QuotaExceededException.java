package aiops.target.usage.quota.domain;

import aiops.target.shared.kernel.TokenCount;
import aiops.target.shared.kernel.WorkspaceId;
import java.io.Serial;

/** 잔여 토큰 부족에 의한 예약 거절. 정책 거절(QUOTA_EXCEEDED), 시스템 장애 아님. */
public final class QuotaExceededException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient WorkspaceId workspaceId;
    private final transient TokenCount requestedTokens;

    public QuotaExceededException(WorkspaceId workspaceId, TokenCount requestedTokens) {
        super("workspace " + workspaceId + ": quota exceeded for " + requestedTokens.value() + " tokens");
        this.workspaceId = workspaceId;
        this.requestedTokens = requestedTokens;
    }

    public WorkspaceId workspaceId() {
        return workspaceId;
    }

    public TokenCount requestedTokens() {
        return requestedTokens;
    }
}
