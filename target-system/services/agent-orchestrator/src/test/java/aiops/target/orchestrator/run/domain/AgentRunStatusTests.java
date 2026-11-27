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
class AgentRunStatusTests {

    private static final Map<AgentRunStatus, Set<AgentRunStatus>> EXPECTED_TRANSITIONS = Map.ofEntries(
            entry(
                    AgentRunStatus.QUEUED,
                    Set.of(
                            AgentRunStatus.QUOTA_RESERVED,
                            AgentRunStatus.REJECTED,
                            AgentRunStatus.FAILED,
                            AgentRunStatus.CANCELLED)),
            entry(
                    AgentRunStatus.QUOTA_RESERVED,
                    Set.of(AgentRunStatus.IN_PROGRESS, AgentRunStatus.CANCELLED, AgentRunStatus.FAILED)),
            entry(
                    AgentRunStatus.IN_PROGRESS,
                    Set.of(
                            AgentRunStatus.IN_PROGRESS,
                            AgentRunStatus.COMPLETED,
                            AgentRunStatus.FAILED,
                            AgentRunStatus.INCOMPLETE,
                            AgentRunStatus.OUTCOME_UNKNOWN,
                            AgentRunStatus.CANCELLED)),
            entry(AgentRunStatus.OUTCOME_UNKNOWN, Set.of(AgentRunStatus.COMPLETED, AgentRunStatus.FAILED)),
            entry(AgentRunStatus.COMPLETED, Set.of()),
            entry(AgentRunStatus.FAILED, Set.of()),
            entry(AgentRunStatus.INCOMPLETE, Set.of()),
            entry(AgentRunStatus.REJECTED, Set.of()),
            entry(AgentRunStatus.CANCELLED, Set.of()));

    private static final Set<AgentRunStatus> TERMINAL = Set.of(
            AgentRunStatus.COMPLETED,
            AgentRunStatus.FAILED,
            AgentRunStatus.INCOMPLETE,
            AgentRunStatus.REJECTED,
            AgentRunStatus.CANCELLED);

    static Stream<Arguments> allowedTransitions() {
        return allPairs().filter(pair -> isExpected(pair));
    }

    static Stream<Arguments> forbiddenTransitions() {
        return allPairs().filter(pair -> !isExpected(pair));
    }

    private static Stream<Arguments> allPairs() {
        return Arrays.stream(AgentRunStatus.values())
                .flatMap(from -> Arrays.stream(AgentRunStatus.values()).map(to -> Arguments.of(from, to)));
    }

    private static boolean isExpected(Arguments pair) {
        Object[] values = pair.get();
        return EXPECTED_TRANSITIONS.get((AgentRunStatus) values[0]).contains((AgentRunStatus) values[1]);
    }

    @Test
    void expectedTableCoversEveryStatus() {
        assertThat(EXPECTED_TRANSITIONS.keySet()).containsExactlyInAnyOrder(AgentRunStatus.values());
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("allowedTransitions")
    void allowsTransitionInTable(AgentRunStatus from, AgentRunStatus to) {
        assertThat(from.canTransitionTo(to)).isTrue();
        assertThat(from.requireTransitionTo(to)).isEqualTo(to);
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("forbiddenTransitions")
    void rejectsTransitionOutsideTable(AgentRunStatus from, AgentRunStatus to) {
        assertThat(from.canTransitionTo(to)).isFalse();
        assertThatThrownBy(() -> from.requireTransitionTo(to))
                .isInstanceOfSatisfying(IllegalStatusTransitionException.class, exception -> {
                    assertThat(exception.from()).isEqualTo(from);
                    assertThat(exception.to()).isEqualTo(to);
                });
    }

    @ParameterizedTest
    @EnumSource(AgentRunStatus.class)
    void terminalStatusHasNoOutgoingTransition(AgentRunStatus status) {
        assertThat(status.isTerminal()).isEqualTo(TERMINAL.contains(status));
        assertThat(status.isTerminal()).isEqualTo(status.allowedNext().isEmpty());
    }
}
