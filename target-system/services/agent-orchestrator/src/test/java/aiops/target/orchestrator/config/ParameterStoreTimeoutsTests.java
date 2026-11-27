package aiops.target.orchestrator.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.util.Optional;
import org.junit.jupiter.api.Test;

class ParameterStoreTimeoutsTests {

    @Test
    void fallsBackWhenParameterStoreIsDisabled() {
        ParameterStoreTimeouts timeouts = new ParameterStoreTimeouts(Optional.empty());

        assertThat(timeouts.resolve("agent-run-timeout", Duration.ofSeconds(20)))
                .isEqualTo(Duration.ofSeconds(20));
    }
}
