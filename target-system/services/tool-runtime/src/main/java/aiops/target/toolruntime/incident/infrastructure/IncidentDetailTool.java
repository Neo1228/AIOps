package aiops.target.toolruntime.incident.infrastructure;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * {@code incident_detail} 툴: Incident 1건의 타임라인(알림, 분류 결정, 조치 상태 전이)과 사람 개입 여부를 조회한다 (ADR-0069).
 */
public final class IncidentDetailTool implements Tool {

    public static final ToolName NAME = new ToolName("incident_detail");

    private static final Pattern UUID_TEXT =
            Pattern.compile("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$");
    private static final int MAX_TIMELINE_ENTRIES = 40;
    private static final int MAX_DETAIL_CHARS = 240;

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(
            InputProperty.requiredString(
                    "incident_id",
                    "Incident UUID from incident_list. Example: 12deed83-607a-4b46-bce5-0ce4aa744d51",
                    36,
                    36),
            InputProperty.optionalString(
                    "schema",
                    "Same schema as the incident_list call that returned incident_id. Empty = public",
                    0,
                    63,
                    ""));

    private final IntelligenceApiClient client;
    private final GrafanaLinks links;

    public IncidentDetailTool(IntelligenceApiClient client, String grafanaPublicUrl) {
        this.client = client;
        this.links = new GrafanaLinks(grafanaPublicUrl);
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Returns one incident timeline: alerts, triage decision, and each remediation state transition "
                + "with actor and human=true when a person acted. "
                + "Use after incident_list to explain what happened, what was automated, and where a human was needed. "
                + "Quote returned values; do not invent steps.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String incidentId = arguments.string("incident_id").toLowerCase(java.util.Locale.ROOT);
        if (!UUID_TEXT.matcher(incidentId).matches()) {
            throw new InvalidToolInputException("arguments.incident_id: must be a UUID");
        }
        String schema = IncidentOutput.schemaOrOperational(arguments.string("schema"));
        try {
            IntelligenceApiClient.Response response =
                    client.get("/v1/incidents/" + incidentId, Map.of("schema", List.of(schema)));
            if (response.status() != 200) return IncidentOutput.unavailable(response, "incident_not_found");
            Map<String, Object> body = response.body();
            Map<String, Object> output = new LinkedHashMap<>();
            output.put("available", true);
            output.put("scope", IncidentOutput.scope(schema));
            output.put("schema", schema);
            output.put("incident", IncidentOutput.summary(body, links, true));
            List<Map<String, Object>> timeline = new ArrayList<>();
            List<?> entries = ApiFields.list(body, "timeline");
            for (Object item : entries) {
                if (timeline.size() == MAX_TIMELINE_ENTRIES) break;
                if (item instanceof Map<?, ?> entry) timeline.add(entry(entry));
            }
            output.put("timeline", timeline);
            output.put(
                    "timeline_truncated",
                    entries.size() > timeline.size() || Boolean.TRUE.equals(body.get("timeline_truncated")));
            return output;
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            return Map.of("available", false, "reason", "interrupted");
        } catch (Exception error) {
            return Map.of("available", false, "reason", "unreachable");
        }
    }

    private static Map<String, Object> entry(Map<?, ?> source) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("at", ApiFields.text(source, "at"));
        out.put("kind", ApiFields.text(source, "kind"));
        out.put("name", ApiFields.text(source, "name"));
        out.put("actor", ApiFields.text(source, "actor"));
        if (Boolean.TRUE.equals(source.get("human"))) out.put("human", true);
        String service = ApiFields.text(source, "service");
        if (service != null && !service.isBlank()) out.put("service", service);
        String reason = ApiFields.text(source, "reason");
        if (reason != null && !reason.isBlank()) out.put("reason", reason);
        Map<?, ?> detail = ApiFields.map(source, "detail");
        if (!detail.isEmpty()) {
            String text = detail.toString();
            out.put("detail", text.length() > MAX_DETAIL_CHARS ? text.substring(0, MAX_DETAIL_CHARS) + "…" : text);
        }
        return out;
    }
}
