package aiops.target.usage.reservation.api;

/** 메시지 본문의 {@code ModelUsageRecorded} v1 계약 위반. 재전달로 해소 불가 → 확인(ack) 없이 DLQ 이동 대상. */
class InvalidModelUsageMessageException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    InvalidModelUsageMessageException(String message) {
        super(message);
    }
}
