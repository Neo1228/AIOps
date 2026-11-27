package aiops.target.usage.reservation.domain;

import java.util.Objects;
import java.util.UUID;

/** 쿼터 예약 식별자. */
public record ReservationId(UUID value) {

    public ReservationId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static ReservationId newId() {
        return new ReservationId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
