package aiops.target.usage.quota.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.TokenCount;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class TokenCountTests {

    @ParameterizedTest
    @ValueSource(longs = {0, 1, Long.MAX_VALUE})
    void acceptsZeroOrPositiveValue(long value) {
        assertThat(TokenCount.of(value).value()).isEqualTo(value);
    }

    @ParameterizedTest
    @ValueSource(longs = {-1, Long.MIN_VALUE})
    void rejectsNegativeValue(long value) {
        assertThatThrownBy(() -> TokenCount.of(value)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void addsTokenCounts() {
        assertThat(TokenCount.of(300).plus(TokenCount.of(200))).isEqualTo(TokenCount.of(500));
    }

    @Test
    void rejectsAdditionBeyondLongRange() {
        assertThatThrownBy(() -> TokenCount.of(Long.MAX_VALUE).plus(TokenCount.of(1)))
                .isInstanceOf(ArithmeticException.class);
    }

    @Test
    void subtractsTokenCountsDownToZero() {
        assertThat(TokenCount.of(500).minus(TokenCount.of(200))).isEqualTo(TokenCount.of(300));
        assertThat(TokenCount.of(500).minus(TokenCount.of(500))).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void rejectsSubtractionBelowZero() {
        assertThatThrownBy(() -> TokenCount.of(200).minus(TokenCount.of(201)))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void ordersByValue() {
        assertThat(TokenCount.of(1)).isLessThan(TokenCount.of(2));
    }
}
