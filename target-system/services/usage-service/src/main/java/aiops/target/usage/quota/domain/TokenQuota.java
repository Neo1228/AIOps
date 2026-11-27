package aiops.target.usage.quota.domain;

import aiops.target.shared.kernel.TokenCount;
import aiops.target.shared.kernel.WorkspaceId;
import java.time.Instant;
import java.util.Objects;

/**
 * 워크스페이스의 기간 내 토큰 한도와 사용량.
 *
 * <p>잔여량 규칙의 기준 정의. 저장소 구현은 같은 규칙을 원자 갱신 조건으로 적용 (ADR-0004).
 *
 * @param limitTokens 기간 내 토큰 한도
 * @param usedTokens 종료 예약의 쿼터 반영 사용량 합계 (확정 사용량, 이벤트 사용량. ADR-0010)
 * @param reservedTokens RESERVED 상태 예약 합계
 */
public record TokenQuota(
        WorkspaceId workspaceId,
        Instant periodStart,
        Instant periodEnd,
        TokenCount limitTokens,
        TokenCount usedTokens,
        TokenCount reservedTokens) {

    public TokenQuota {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(periodStart, "periodStart must not be null");
        Objects.requireNonNull(periodEnd, "periodEnd must not be null");
        Objects.requireNonNull(limitTokens, "limitTokens must not be null");
        Objects.requireNonNull(usedTokens, "usedTokens must not be null");
        Objects.requireNonNull(reservedTokens, "reservedTokens must not be null");
        if (!periodEnd.isAfter(periodStart)) {
            throw new IllegalArgumentException("periodEnd must be after periodStart");
        }
    }

    /**
     * 잔여 토큰: {@code limit - used - reserved}, 0 미만이면 0.
     *
     * <p>확정 사용량이 예약량을 넘으면 사용량 합계가 한도를 넘을 수 있어 0으로 고정.
     */
    public TokenCount remainingTokens() {
        long remaining = limitTokens.value() - usedTokens.value() - reservedTokens.value();
        return TokenCount.of(Math.max(0, remaining));
    }

    public boolean canReserve(TokenCount requested) {
        Objects.requireNonNull(requested, "requested must not be null");
        return remainingTokens().compareTo(requested) >= 0;
    }

    /** 예약량 가산. 잔여 토큰 부족 시 {@link QuotaExceededException}. */
    public TokenQuota reserve(TokenCount requested) {
        if (!canReserve(requested)) {
            throw new QuotaExceededException(workspaceId, requested);
        }
        return withAmounts(usedTokens, reservedTokens.plus(requested));
    }

    /** 확정: 예약량 차감, 실제 사용량 가산. */
    public TokenQuota capture(TokenCount reserved, TokenCount used) {
        return withAmounts(usedTokens.plus(used), reservedTokens.minus(reserved));
    }

    /** 해제·만료: 예약량 전량 반환. */
    public TokenQuota release(TokenCount reserved) {
        return withAmounts(usedTokens, reservedTokens.minus(reserved));
    }

    /** 예약 밖 사용량 가산: 해제·만료 예약의 이벤트 사용량, 종료 예약에 지연 도착한 이벤트 사용량 (ADR-0010). */
    public TokenQuota addUsage(TokenCount used) {
        return withAmounts(usedTokens.plus(used), reservedTokens);
    }

    private TokenQuota withAmounts(TokenCount used, TokenCount reserved) {
        return new TokenQuota(workspaceId, periodStart, periodEnd, limitTokens, used, reserved);
    }
}
