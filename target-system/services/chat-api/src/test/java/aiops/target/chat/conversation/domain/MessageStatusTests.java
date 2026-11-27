package aiops.target.chat.conversation.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Set;
import java.util.stream.Stream;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

class MessageStatusTests {

    private static final Set<String> ALLOWED = Set.of(
            "IN_PROGRESS>OUTCOME_UNKNOWN",
            "IN_PROGRESS>COMPLETED",
            "IN_PROGRESS>FAILED",
            "OUTCOME_UNKNOWN>COMPLETED",
            "OUTCOME_UNKNOWN>FAILED");

    static Stream<Arguments> allTransitions() {
        return Stream.of(MessageStatus.values())
                .flatMap(from -> Stream.of(MessageStatus.values()).map(to -> Arguments.of(from, to)));
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("allTransitions")
    void allowsOnlyTransitionsInTable(MessageStatus from, MessageStatus to) {
        assertThat(from.canTransitionTo(to)).isEqualTo(ALLOWED.contains(from + ">" + to));
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("statuses")
    void onlyInProgressAndOutcomeUnknownAreNonTerminal(MessageStatus status) {
        assertThat(status.isTerminal())
                .isEqualTo(status != MessageStatus.IN_PROGRESS && status != MessageStatus.OUTCOME_UNKNOWN);
    }

    static Stream<MessageStatus> statuses() {
        return Stream.of(MessageStatus.values());
    }
}
