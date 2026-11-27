package aiops.target.orchestrator.run.domain;

import static java.util.Map.entry;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.util.Arrays;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.EnumSource;
import org.junit.jupiter.params.provider.MethodSource;

/** 전이 표 전체 검증: 허용 전이 성공, 나머지 전부 실패. 기대 표는 상태도에서 옮긴 독립 사본. */
class AgentStepStatusTests {

    private static final Map<AgentStepStatus, Set<AgentStepStatus>> EXPECTED_TRANSITIONS = Map.ofEntries(
            entry(
                    AgentStepStatus.IN_PROGRESS,
                    Set.of(AgentStepStatus.COMPLETED, AgentStepStatus.FAILED, AgentStepStatus.TIMED_OUT)),
            entry(AgentStepStatus.COMPLETED, Set.of()),
            entry(AgentStepStatus.FAILED, Set.of()),
            entry(AgentStepStatus.TIMED_OUT, Set.of()));

    private static final Set<AgentStepStatus> TERMINAL =
            Set.of(AgentStepStatus.COMPLETED, AgentStepStatus.FAILED, AgentStepStatus.TIMED_OUT);

    static Stream<Arguments> allowedTransitions() {
        return allPairs().filter(pair -> isExpected(pair));
    }

    static Stream<Arguments> forbiddenTransitions() {
        return allPairs().filter(pair -> !isExpected(pair));
    }

    private static Stream<Arguments> allPairs() {
        return Arrays.stream(AgentStepStatus.values())
                .flatMap(from -> Arrays.stream(AgentStepStatus.values()).map(to -> Arguments.of(from, to)));
    }

    private static boolean isExpected(Arguments pair) {
        Object[] values = pair.get();
        return EXPECTED_TRANSITIONS.get((AgentStepStatus) values[0]).contains((AgentStepStatus) values[1]);
    }

    @Test
    void expectedTableCoversEveryStatus() {
        assertThat(EXPECTED_TRANSITIONS.keySet()).containsExactlyInAnyOrder(AgentStepStatus.values());
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("allowedTransitions")
    void allowsTransitionInTable(AgentStepStatus from, AgentStepStatus to) {
        assertThat(from.canTransitionTo(to)).isTrue();
        assertThat(from.requireTransitionTo(to)).isEqualTo(to);
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("forbiddenTransitions")
    void rejectsTransitionOutsideTable(AgentStepStatus from, AgentStepStatus to) {
        assertThat(from.canTransitionTo(to)).isFalse();
        assertThatThrownBy(() -> from.requireTransitionTo(to))
                .isInstanceOfSatisfying(IllegalStatusTransitionException.class, exception -> {
                    assertThat(exception.from()).isEqualTo(from);
                    assertThat(exception.to()).isEqualTo(to);
                });
    }

    @ParameterizedTest
    @EnumSource(AgentStepStatus.class)
    void terminalStatusHasNoOutgoingTransition(AgentStepStatus status) {
        assertThat(status.isTerminal()).isEqualTo(TERMINAL.contains(status));
        assertThat(status.isTerminal()).isEqualTo(status.allowedNext().isEmpty());
    }
}
