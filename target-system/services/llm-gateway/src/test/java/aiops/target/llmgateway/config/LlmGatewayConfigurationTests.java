package aiops.target.llmgateway.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import org.junit.jupiter.api.Test;

class LlmGatewayConfigurationTests {

    @Test
    void parsesSsmTimeoutValuesInSimpleAndIsoFormats() {
        assertThat(LlmGatewayConfiguration.parseTimeout("10s")).contains(Duration.ofSeconds(10));
        assertThat(LlmGatewayConfiguration.parseTimeout(" 50ms ")).contains(Duration.ofMillis(50));
        assertThat(LlmGatewayConfiguration.parseTimeout("PT2S")).contains(Duration.ofSeconds(2));
    }

    @Test
    void ignoresUnreadableOrNonPositiveTimeouts() {
        assertThat(LlmGatewayConfiguration.parseTimeout("ten seconds")).isEmpty();
        assertThat(LlmGatewayConfiguration.parseTimeout("0s")).isEmpty();
        assertThat(LlmGatewayConfiguration.parseTimeout("-1s")).isEmpty();
        assertThat(LlmGatewayConfiguration.parseTimeout("10")).isEmpty();
    }
}
