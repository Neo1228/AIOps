package aiops.target.usage.reservation.api;

/** 수신 메시지 1건의 처리 후 조치. */
public enum MessageDisposition {
    /** 처리 완료·중복: 큐에서 삭제(ack). */
    ACKNOWLEDGE,
    /** 처리 실패: 삭제 없음 → visibility timeout 뒤 재전달, maxReceiveCount 초과 시 DLQ 이동. */
    RETAIN
}
