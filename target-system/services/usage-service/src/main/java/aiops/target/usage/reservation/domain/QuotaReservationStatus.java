package aiops.target.usage.reservation.domain;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.util.Set;

/**
 * 쿼터 예약 상태. 전이 표의 유일한 정의 위치.
 *
 * <p>근거: docs/architecture/target-system.md §5 QuotaReservation 상태도. EXPIRED 전이는 정리 작업(sweeper) 전용.
 */
public enum QuotaReservationStatus {
    RESERVED,
    CAPTURED,
    RELEASED,
    EXPIRED;

    private static final String ENTITY = "QuotaReservation";

    /** 허용되는 다음 상태. 종료 상태는 빈 집합. */
    public Set<QuotaReservationStatus> allowedNext() {
        return switch (this) {
            case RESERVED -> Set.of(CAPTURED, RELEASED, EXPIRED);
            case CAPTURED, RELEASED, EXPIRED -> Set.of();
        };
    }

    public boolean isTerminal() {
        return allowedNext().isEmpty();
    }

    public boolean canTransitionTo(QuotaReservationStatus next) {
        return allowedNext().contains(next);
    }

    /**
     * 전이 표 검사. 표 밖 전이면 {@link IllegalStatusTransitionException}.
     *
     * @return 검사를 통과한 다음 상태
     */
    public QuotaReservationStatus requireTransitionTo(QuotaReservationStatus next) {
        if (!canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, this, next);
        }
        return next;
    }
}
