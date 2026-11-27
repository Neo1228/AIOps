package aiops.target.toolruntime.time.infrastructure;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.time.Clock;
import java.time.DateTimeException;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;

/**
 * {@code current_time} 툴: 지정 시간대(IANA 이름 또는 UTC 오프셋)의 현재 시각, 초 단위.
 *
 * <p>미지원 시간대는 {@link InvalidToolInputException}. 시각 출처는 주입된 {@link Clock} (테스트: 고정 시계).
 */
public final class CurrentTimeTool implements Tool {

    public static final ToolName NAME = new ToolName("current_time");

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(InputProperty.optionalString(
            "timezone", "IANA time zone name or UTC offset. Examples: Asia/Seoul, UTC, +09:00", 1, 64, "UTC"));

    private final Clock clock;

    public CurrentTimeTool(Clock clock) {
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Returns the current date and time in the requested time zone.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        ZoneId zone = zoneOf(arguments.string("timezone"));
        Instant now = clock.instant().truncatedTo(ChronoUnit.SECONDS);
        ZonedDateTime local = now.atZone(zone);
        Map<String, Object> output = new LinkedHashMap<>();
        output.put("timezone", zone.getId());
        output.put("local_time", DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(local));
        output.put("utc_offset", local.getOffset().getId());
        output.put("utc_time", now.toString());
        return output;
    }

    private static ZoneId zoneOf(String timezone) {
        try {
            return ZoneId.of(timezone);
        } catch (DateTimeException e) {
            throw new InvalidToolInputException("arguments.timezone: is not a supported time zone");
        }
    }
}
