package aiops.usage.quota.application;

import aiops.usage.quota.domain.TokenQuota;
import aiops.usage.quota.domain.TokenQuotaRepository;
import aiops.usage.quota.domain.WorkspaceId;
import aiops.usage.quota.domain.WorkspaceNotFoundException;

/** 워크스페이스 토큰 쿼터 조회. */
public class TokenQuotaService {

    private final TokenQuotaRepository tokenQuotas;

    public TokenQuotaService(TokenQuotaRepository tokenQuotas) {
        this.tokenQuotas = tokenQuotas;
    }

    /** 현재 기간 쿼터. 미등록 워크스페이스는 {@link WorkspaceNotFoundException}. */
    public TokenQuota getTokenQuota(WorkspaceId workspaceId) {
        return tokenQuotas
                .findByWorkspaceId(workspaceId)
                .orElseThrow(() -> new WorkspaceNotFoundException(workspaceId));
    }
}
