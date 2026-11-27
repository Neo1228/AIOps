package aiops.target.usage.quota.domain;

import aiops.target.shared.kernel.TokenCount;
import aiops.target.shared.kernel.WorkspaceId;
import java.time.Instant;
import java.util.Optional;

/**
 * 토큰 쿼터 저장소 포트.
 *
 * <p>갱신 메서드는 호출자 트랜잭션 안에서 실행. 잔여량 판정은 {@link TokenQuota#canReserve}와 같은 규칙의 원자 갱신.
 */
public interface TokenQuotaRepository {

    Optional<TokenQuota> findByWorkspaceId(WorkspaceId workspaceId);

    /**
     * 잔여 토큰이 충분할 때만 예약량 가산 (판정과 갱신의 원자 처리).
     *
     * @return 가산 성공 여부. 잔여 부족 또는 워크스페이스 부재 시 false
     */
    boolean reserveTokens(WorkspaceId workspaceId, TokenCount requested, Instant now);

    /** 확정: 예약량 차감, 실제 사용량 가산. */
    void captureTokens(WorkspaceId workspaceId, TokenCount reserved, TokenCount used, Instant now);

    /** 해제·만료: 예약량 차감. */
    void releaseTokens(WorkspaceId workspaceId, TokenCount reserved, Instant now);

    /** 예약 밖 사용량 가산 ({@link TokenQuota#addUsage}). 한도 초과 허용 (이미 소비된 토큰). */
    void addUsedTokens(WorkspaceId workspaceId, TokenCount used, Instant now);
}
