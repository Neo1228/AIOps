package aiops.target.llmgateway.invocation.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import org.junit.jupiter.api.Test;

class ValueObjectsTests {

    @Test
    void modelAliasRejectsBlankAndTooLongValues() {
        assertThatThrownBy(() -> new ModelAlias(" ")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new ModelAlias("a".repeat(129))).isInstanceOf(IllegalArgumentException.class);
        assertThat(new ModelAlias("a".repeat(128)).value()).hasSize(128);
    }

    @Test
    void traceparentAcceptsOnlyW3cFormat() {
        assertThat(new Traceparent("00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01").value())
                .startsWith("00-");
        assertThatThrownBy(() -> new Traceparent("00-XYZ-00f067aa0ba902b7-01"))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void tokenUsageRejectsNegativeCounts() {
        assertThatThrownBy(() -> new TokenUsage(-1, 0)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new TokenUsage(0, -1)).isInstanceOf(IllegalArgumentException.class);
        assertThat(new TokenUsage(0, 0)).isEqualTo(new TokenUsage(0, 0));
    }

    @Test
    void modelPromptRequiresMessagesAndPositiveMaxOutputTokens() {
        ModelAlias model = new ModelAlias("aiops-chat-small");
        List<ModelMessage> messages = List.of(new ModelMessage(ModelMessageRole.USER, "hi", null, null));

        assertThatThrownBy(() -> new ModelPrompt(model, List.of(), List.of(), null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new ModelPrompt(model, messages, List.of(), 0))
                .isInstanceOf(IllegalArgumentException.class);
        assertThat(new ModelPrompt(model, messages, null, 16).tools()).isEmpty();
    }
}
