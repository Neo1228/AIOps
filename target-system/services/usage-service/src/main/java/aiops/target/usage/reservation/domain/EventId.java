package aiops.target.usage.reservation.domain;

import java.util.Objects;
import java.util.UUID;

/** 이벤트 식별자 ({@code event_id}). 소비 측 중복 판정 키. */
public record EventId(UUID value) {

    public EventId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
