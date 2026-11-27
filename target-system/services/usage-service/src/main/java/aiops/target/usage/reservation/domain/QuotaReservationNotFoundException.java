package aiops.target.usage.reservation.domain;

import java.io.Serial;

/** 존재하지 않는 쿼터 예약. */
public final class QuotaReservationNotFoundException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient ReservationId reservationId;

    public QuotaReservationNotFoundException(ReservationId reservationId) {
        super("quota reservation " + reservationId + " not found");
        this.reservationId = reservationId;
    }

    public ReservationId reservationId() {
        return reservationId;
    }
}
