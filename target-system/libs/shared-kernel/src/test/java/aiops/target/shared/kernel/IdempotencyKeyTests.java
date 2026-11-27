package aiops.target.shared.kernel;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;

class IdempotencyKeyTests {

    @Test
    void acceptsValueFromOneToMaxLengthChars() {
        assertThat(new IdempotencyKey("k").value()).isEqualTo("k");
        assertThat(new IdempotencyKey("k".repeat(IdempotencyKey.MAX_LENGTH)).value())
                .hasSize(IdempotencyKey.MAX_LENGTH);
    }

    @Test
    void rejectsBlankOrTooLongValue() {
        assertThatThrownBy(() -> new IdempotencyKey(" \t ")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new IdempotencyKey("")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new IdempotencyKey("k".repeat(IdempotencyKey.MAX_LENGTH + 1)))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsNull() {
        assertThatThrownBy(() -> new IdempotencyKey(null)).isInstanceOf(NullPointerException.class);
    }
}
