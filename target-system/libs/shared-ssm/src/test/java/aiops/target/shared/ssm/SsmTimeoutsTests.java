package aiops.target.shared.ssm;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.util.Optional;
import org.junit.jupiter.api.Test;

class SsmTimeoutsTests {

    @Test
    void parsesValuesWithUnitOrIsoFormat() {
        assertThat(SsmTimeouts.parse("p", "25s")).contains(Duration.ofSeconds(25));
        assertThat(SsmTimeouts.parse("p", " 500ms ")).contains(Duration.ofMillis(500));
        assertThat(SsmTimeouts.parse("p", "PT20S")).contains(Duration.ofSeconds(20));
    }

    @Test
    void ignoresUnitlessNonPositiveAndUnreadableValues() {
        assertThat(SsmTimeouts.parse("p", "25000")).isEmpty();
        assertThat(SsmTimeouts.parse("p", "0s")).isEmpty();
        assertThat(SsmTimeouts.parse("p", "-1s")).isEmpty();
        assertThat(SsmTimeouts.parse("p", "soon")).isEmpty();
    }

    @Test
    void resolveUsesParsedValueWhenPresent() {
        assertThat(SsmTimeouts.resolve("p", Duration.ofSeconds(20), Optional.of("12s")))
                .isEqualTo(Duration.ofSeconds(12));
    }

    @Test
    void resolveFallsBackWhenAbsentOrIgnored() {
        assertThat(SsmTimeouts.resolve("p", Duration.ofSeconds(20), Optional.empty()))
                .isEqualTo(Duration.ofSeconds(20));
        assertThat(SsmTimeouts.resolve("p", Duration.ofSeconds(20), Optional.of("12")))
                .isEqualTo(Duration.ofSeconds(20));
    }
}
