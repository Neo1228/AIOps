package aiops.target.usage.reservation.domain;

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
class QuotaReservationStatusTests {

    private static final Map<QuotaReservationStatus, Set<QuotaReservationStatus>> EXPECTED_TRANSITIONS = Map.ofEntries(
            entry(
                    QuotaReservationStatus.RESERVED,
                    Set.of(
                            QuotaReservationStatus.CAPTURED,
                            QuotaReservationStatus.RELEASED,
                            QuotaReservationStatus.EXPIRED)),
            entry(QuotaReservationStatus.CAPTURED, Set.of()),
            entry(QuotaReservationStatus.RELEASED, Set.of()),
            entry(QuotaReservationStatus.EXPIRED, Set.of()));

    private static final Set<QuotaReservationStatus> TERMINAL =
            Set.of(QuotaReservationStatus.CAPTURED, QuotaReservationStatus.RELEASED, QuotaReservationStatus.EXPIRED);

    static Stream<Arguments> allowedTransitions() {
        return allPairs().filter(pair -> isExpected(pair));
    }

    static Stream<Arguments> forbiddenTransitions() {
        return allPairs().filter(pair -> !isExpected(pair));
    }

    private static Stream<Arguments> allPairs() {
        return Arrays.stream(QuotaReservationStatus.values())
                .flatMap(from -> Arrays.stream(QuotaReservationStatus.values()).map(to -> Arguments.of(from, to)));
    }

    private static boolean isExpected(Arguments pair) {
        Object[] values = pair.get();
        return EXPECTED_TRANSITIONS.get((QuotaReservationStatus) values[0]).contains((QuotaReservationStatus)
                values[1]);
    }

    @Test
    void expectedTableCoversEveryStatus() {
        assertThat(EXPECTED_TRANSITIONS.keySet()).containsExactlyInAnyOrder(QuotaReservationStatus.values());
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("allowedTransitions")
    void allowsTransitionInTable(QuotaReservationStatus from, QuotaReservationStatus to) {
        assertThat(from.canTransitionTo(to)).isTrue();
        assertThat(from.requireTransitionTo(to)).isEqualTo(to);
    }

    @ParameterizedTest(name = "{0} -> {1}")
    @MethodSource("forbiddenTransitions")
    void rejectsTransitionOutsideTable(QuotaReservationStatus from, QuotaReservationStatus to) {
        assertThat(from.canTransitionTo(to)).isFalse();
        assertThatThrownBy(() -> from.requireTransitionTo(to))
                .isInstanceOfSatisfying(IllegalStatusTransitionException.class, exception -> {
                    assertThat(exception.from()).isEqualTo(from);
                    assertThat(exception.to()).isEqualTo(to);
                });
    }

    @ParameterizedTest
    @EnumSource(QuotaReservationStatus.class)
    void terminalStatusHasNoOutgoingTransition(QuotaReservationStatus status) {
        assertThat(status.isTerminal()).isEqualTo(TERMINAL.contains(status));
        assertThat(status.isTerminal()).isEqualTo(status.allowedNext().isEmpty());
    }
}
