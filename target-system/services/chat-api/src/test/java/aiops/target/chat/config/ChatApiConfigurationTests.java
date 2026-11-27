package aiops.target.chat.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import org.junit.jupiter.api.Test;

class ChatApiConfigurationTests {

    @Test
    void parsesTimeoutWithUnitOrIsoFormat() {
        assertThat(ChatApiConfiguration.parseTimeout("25s")).contains(Duration.ofSeconds(25));
        assertThat(ChatApiConfiguration.parseTimeout(" 500ms ")).contains(Duration.ofMillis(500));
        assertThat(ChatApiConfiguration.parseTimeout("PT25S")).contains(Duration.ofSeconds(25));
    }

    @Test
    void ignoresUnitlessNonPositiveOrUnreadableTimeout() {
        assertThat(ChatApiConfiguration.parseTimeout("25000")).isEmpty();
        assertThat(ChatApiConfiguration.parseTimeout("0s")).isEmpty();
        assertThat(ChatApiConfiguration.parseTimeout("-1s")).isEmpty();
        assertThat(ChatApiConfiguration.parseTimeout("soon")).isEmpty();
    }
}
