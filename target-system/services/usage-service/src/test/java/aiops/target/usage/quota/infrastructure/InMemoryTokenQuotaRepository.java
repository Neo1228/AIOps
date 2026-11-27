package aiops.target.usage.quota.infrastructure;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;

/** 테스트 대역: 메모리 토큰 쿼터 저장소. 잔여량 판정은 {@link TokenQuota} 도메인 규칙 그대로 사용. */
public final class InMemoryTokenQuotaRepository implements TokenQuotaRepository, InMemoryTransactions.Participant {

    private Map<WorkspaceId, TokenQuota> quotas = new HashMap<>();

    public void put(TokenQuota quota) {
        quotas.put(quota.workspaceId(), quota);
    }

    @Override
    public Optional<TokenQuota> findByWorkspaceId(WorkspaceId workspaceId) {
        return Optional.ofNullable(quotas.get(workspaceId));
    }

    @Override
    public boolean reserveTokens(WorkspaceId workspaceId, TokenCount requested, Instant now) {
        TokenQuota quota = quotas.get(workspaceId);
        if (quota == null || !quota.canReserve(requested)) {
            return false;
        }
        quotas.put(workspaceId, quota.reserve(requested));
        return true;
    }

    @Override
    public void captureTokens(WorkspaceId workspaceId, TokenCount reserved, TokenCount used, Instant now) {
        quotas.put(workspaceId, require(workspaceId).capture(reserved, used));
    }

    @Override
    public void releaseTokens(WorkspaceId workspaceId, TokenCount reserved, Instant now) {
        quotas.put(workspaceId, require(workspaceId).release(reserved));
    }

    @Override
    public void addUsedTokens(WorkspaceId workspaceId, TokenCount used, Instant now) {
        quotas.put(workspaceId, require(workspaceId).addUsage(used));
    }

    private TokenQuota require(WorkspaceId workspaceId) {
        TokenQuota quota = quotas.get(workspaceId);
        if (quota == null) {
            throw new IllegalStateException("token quota missing for workspace " + workspaceId);
        }
        return quota;
    }

    @Override
    public Object snapshot() {
        return Map.copyOf(quotas);
    }

    @Override
    @SuppressWarnings("unchecked")
    public void restore(Object snapshot) {
        quotas = new HashMap<>((Map<WorkspaceId, TokenQuota>) snapshot);
    }
}
