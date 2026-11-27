package aiops.target.usage.reservation.application;

/** {@link ModelUsageService#recordModelUsage} 처리 결과. 소비자의 확인(ack)·지표 구분 근거. */
public enum UsageRecordingResult {
    /** RESERVED 예약에 이벤트 사용량 기록. 쿼터 반영은 확정·해제·만료 시점. */
    RECORDED_TO_RESERVATION,
    /** 종료 예약에 지연 도착: 이벤트 사용량 기록과 쿼터 사용량 직접 가산(증가분). */
    RECORDED_TO_QUOTA,
    /** 같은 {@code event_id} 처리 기록 존재: 변경 없음. */
    DUPLICATE_IGNORED
}
