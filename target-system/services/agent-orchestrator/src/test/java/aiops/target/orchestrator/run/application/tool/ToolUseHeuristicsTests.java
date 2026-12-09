package aiops.target.orchestrator.run.application.tool;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class ToolUseHeuristicsTests {

    @Test
    void dateRangesAreNotArithmetic() {
        assertThat(ToolUseHeuristics.requiresCalculator("2026-12-08 22:00부터 22:30 사이의 인프라 증거"))
                .isFalse();
        assertThat(ToolUseHeuristics.requiresCalculator("2026-12-08T13:00:00Z부터 2026-12-08T14:00:00Z"))
                .isFalse();
    }

    @Test
    void arithmeticStillDetected() {
        assertThat(ToolUseHeuristics.requiresCalculator("12 * 7")).isTrue();
        assertThat(ToolUseHeuristics.requiresCalculator("100 나누기 4")).isTrue();
    }
}
