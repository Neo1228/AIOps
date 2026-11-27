package aiops.target.usage.reservation.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.UUID;
import org.junit.jupiter.api.Test;

class ReservationIdTests {

    @Test
    void rejectsNullValue() {
        assertThatThrownBy(() -> new ReservationId(null)).isInstanceOf(NullPointerException.class);
    }

    @Test
    void generatesDistinctIds() {
        assertThat(ReservationId.newId()).isNotEqualTo(ReservationId.newId());
    }

    @Test
    void comparesByValue() {
        UUID value = UUID.randomUUID();

        assertThat(new ReservationId(value)).isEqualTo(new ReservationId(value));
        assertThat(new ReservationId(value)).hasToString(value.toString());
    }
}
