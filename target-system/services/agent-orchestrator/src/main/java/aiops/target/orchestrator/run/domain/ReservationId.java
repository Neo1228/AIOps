package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.UUID;

/** 쿼터 예약 식별자 (usage-service 소유). */
public record ReservationId(UUID value) {

    public ReservationId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
