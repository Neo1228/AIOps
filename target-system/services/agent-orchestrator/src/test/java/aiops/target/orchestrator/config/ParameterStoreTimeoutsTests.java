package aiops.target.orchestrator.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.util.Optional;
import org.junit.jupiter.api.Test;

class ParameterStoreTimeoutsTests {

    @Test
    void parsesValuesWithUnitOrIsoFormat() {
        assertThat(ParameterStoreTimeouts.parse("p", "12s")).contains(Duration.ofSeconds(12));
        assertThat(ParameterStoreTimeouts.parse("p", " 500ms ")).contains(Duration.ofMillis(500));
        assertThat(ParameterStoreTimeouts.parse("p", "PT20S")).contains(Duration.ofSeconds(20));
    }

    @Test
    void ignoresUnitlessNonPositiveAndUnreadableValues() {
        assertThat(ParameterStoreTimeouts.parse("p", "12")).isEmpty();
        assertThat(ParameterStoreTimeouts.parse("p", "0s")).isEmpty();
        assertThat(ParameterStoreTimeouts.parse("p", "-1s")).isEmpty();
        assertThat(ParameterStoreTimeouts.parse("p", "soon")).isEmpty();
    }

    @Test
    void fallsBackWhenParameterStoreIsDisabled() {
        ParameterStoreTimeouts timeouts = new ParameterStoreTimeouts(Optional.empty());

        assertThat(timeouts.resolve("agent-run-timeout", Duration.ofSeconds(20)))
                .isEqualTo(Duration.ofSeconds(20));
    }
}
