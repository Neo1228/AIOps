package aiops.target.toolruntime.time.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.Map;
import org.junit.jupiter.api.Test;

class CurrentTimeToolTests {

    private final CurrentTimeTool tool =
            new CurrentTimeTool(Clock.fixed(Instant.parse("2026-11-27T10:15:30.987Z"), ZoneOffset.UTC));

    private Map<String, Object> execute(Map<String, Object> arguments) {
        return tool.execute(tool.inputSchema().validate(arguments));
    }

    @Test
    void defaultsToUtc() {
        assertThat(execute(Map.of()))
                .containsExactly(
                        Map.entry("timezone", "UTC"),
                        Map.entry("local_time", "2026-11-27T10:15:30Z"),
                        Map.entry("utc_offset", "Z"),
                        Map.entry("utc_time", "2026-11-27T10:15:30Z"));
    }

    @Test
    void convertsToRequestedZone() {
        assertThat(execute(Map.of("timezone", "Asia/Seoul")))
                .containsEntry("timezone", "Asia/Seoul")
                .containsEntry("local_time", "2026-11-27T19:15:30+09:00")
                .containsEntry("utc_offset", "+09:00")
                .containsEntry("utc_time", "2026-11-27T10:15:30Z");
        assertThat(execute(Map.of("timezone", "America/New_York")))
                .containsEntry("local_time", "2026-11-27T05:15:30-05:00");
        assertThat(execute(Map.of("timezone", "+05:30"))).containsEntry("local_time", "2026-11-27T15:45:30+05:30");
    }

    @Test
    void keepsSecondsWhenTheyAreZero() {
        CurrentTimeTool onTheMinute =
                new CurrentTimeTool(Clock.fixed(Instant.parse("2026-11-27T10:00:00Z"), ZoneOffset.UTC));

        assertThat(onTheMinute.execute(onTheMinute.inputSchema().validate(Map.of("timezone", "Asia/Seoul"))))
                .containsEntry("local_time", "2026-11-27T19:00:00+09:00")
                .containsEntry("utc_time", "2026-11-27T10:00:00Z");
    }

    @Test
    void rejectsUnknownTimeZone() {
        for (String zone : new String[] {"Mars/Olympus", "KST", "+25:00", "../../etc"}) {
            assertThatThrownBy(() -> execute(Map.of("timezone", zone)))
                    .isInstanceOf(InvalidToolInputException.class)
                    .hasMessage("arguments.timezone: is not a supported time zone");
        }
    }

    @Test
    void rejectsNonStringTimeZone() {
        assertThatThrownBy(() -> execute(Map.of("timezone", 9)))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.timezone: must be a string");
    }
}
