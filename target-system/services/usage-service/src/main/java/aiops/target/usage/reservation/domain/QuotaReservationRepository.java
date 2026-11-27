package aiops.target.usage.reservation.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

/**
 * 쿼터 예약 저장소 포트. 갱신 메서드는 호출자 트랜잭션 안에서 실행, 전이 이력({@code quota_reservation_status_history}) 함께 기록.
 *
 * <p>근거: docs/guides/design-conventions.md §4 저장 규칙.
 */
public interface QuotaReservationRepository {

    Optional<QuotaReservation> findById(ReservationId id);

    Optional<QuotaReservation> findByIdempotencyKey(IdempotencyKey idempotencyKey);

    /**
     * 새 예약 저장과 생성 이력(→ RESERVED) 기록.
     *
     * @param reason 전이를 일으킨 동작 (operationId)
     * @return 저장 여부. 같은 멱등 키의 예약 존재 시 false (저장 없음)
     */
    boolean add(QuotaReservation reservation, String reason);

    /**
     * 조건부 상태 전이 저장: {@code status = expectedStatus AND version = reservation.version()}일 때만 갱신, 버전 증가, 이력 기록.
     *
     * @param reason 전이를 일으킨 동작 (operationId)
     * @return 갱신 여부. 갱신 행 0이면 false (동시성 충돌)
     */
    boolean update(QuotaReservation reservation, QuotaReservationStatus expectedStatus, String reason);

    /**
     * 조건부 사용량 저장 ({@code used_tokens}, {@code recorded_tokens}): {@code status = reservation.status() AND version =
     * reservation.version()}일 때만 갱신, 버전 증가. 상태 전이가 아니므로 이력 미기록.
     *
     * @return 갱신 여부. 갱신 행 0이면 false (동시성 충돌)
     */
    boolean updateUsage(QuotaReservation reservation);

    /**
     * 만료 시각이 지난({@code expires_at <= now}) RESERVED 예약 식별자 (만료 시각 오름차순, 최대 limit건). 정리 작업(sweeper) 입력.
     *
     * <p>조회 행 잠금({@code FOR UPDATE SKIP LOCKED}): 다른 트랜잭션이 잠근 행은 제외 → 다중 인스턴스 정리 작업 간 대상 분리. 잠금은 호출자
     * 트랜잭션 종료까지 유지되므로 반드시 호출자 트랜잭션 안에서 호출.
     */
    List<ReservationId> listExpiredReservationIds(Instant now, int limit);
}
