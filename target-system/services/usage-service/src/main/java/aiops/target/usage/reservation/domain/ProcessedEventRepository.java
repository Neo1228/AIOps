package aiops.target.usage.reservation.domain;

import java.time.Instant;

/**
 * 처리 완료 이벤트 기록 저장소 포트 ({@code processed_event}). 호출자 트랜잭션 안에서 실행 → 사용량 갱신과 함께 커밋·롤백.
 *
 * <p>근거: design-conventions §5.3 (event_id 기준 멱등, DB unique 제약), ADR-0010.
 */
public interface ProcessedEventRepository {

    /**
     * 처리 기록 추가. 같은 {@code eventId}의 동시 INSERT는 unique 인덱스 대기 후 판정.
     *
     * @return 추가 여부. 같은 {@code eventId} 기록 존재 시 false (중복 전달)
     */
    boolean add(EventId eventId, String eventType, ReservationId reservationId, Instant processedAt);
}
