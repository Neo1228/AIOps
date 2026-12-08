package aiops.target.orchestrator.run.application.tool;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ToolSelectionPolicyTests {

    private final ToolSelectionPolicy policy = new ToolSelectionPolicy();

    @Test
    void rejectsCalculatorForNonArithmeticInput() {
        assertThat(policy.violation(new ToolCall("c1", "calculator", Map.of("expression", "1+1")), "프랑스의 수도는?"))
                .isPresent();
    }

    @Test
    void allowsCalculatorWhenExplicitlyMentioned() {
        assertThat(policy.violation(new ToolCall("c1", "calculator", Map.of("expression", "1+1")), "계산기 도구로 확인해"))
                .isEmpty();
        assertThat(policy.violation(new ToolCall("c1", "calculator", Map.of("expression", "1+1")), "12*7"))
                .isEmpty();
    }

    @Test
    void rejectsCurrentTimeWithoutTimeIntent() {
        assertThat(policy.violation(new ToolCall("c1", "current_time", Map.of()), "프랑스의 수도는?"))
                .isPresent();
        assertThat(policy.violation(new ToolCall("c1", "current_time", Map.of()), "현재 시각"))
                .isEmpty();
    }
}
