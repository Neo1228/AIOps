package aiops.target.usage.reservation.application;

import aiops.target.usage.reservation.domain.EventId;
import aiops.target.usage.reservation.domain.ReservationId;

/** 이벤트의 워크스페이스·Agent Run이 예약과 불일치. 재시도로 해소 불가한 이벤트 내용 오류. */
public class ModelUsageMismatchException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public ModelUsageMismatchException(EventId eventId, ReservationId reservationId) {
        super("event " + eventId + " does not match workspace or run of reservation " + reservationId);
    }
}
