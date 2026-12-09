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
import java.util.Set;

/**
 * {@code incident_list} 툴: Incident Intelligence가 기록한 최근 Incident와 처리 결과(자동 조치, 사람 호출 등)를 조회한다.
 * 항목마다 근거 구간의 Grafana 링크와 {@code capture_evidence} 인자를 제공한다 (ADR-0069).
 */
public final class IncidentListTool implements Tool {

    public static final ToolName NAME = new ToolName("incident_list");

    static final Set<String> OUTCOMES = Set.of(
            "AUTO_REMEDIATED",
            "REMEDIATED_WITH_APPROVAL",
            "HUMAN_REQUIRED",
            "AUTO_CLOSED",
            "CORRELATED",
            "IN_PROGRESS",
            "UNTRIAGED");

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(
            InputProperty.optionalInteger(
                    "days",
                    "Look back this many days. 0 (default) = scope default: 7 for operational, whole record "
                            + "for an experiment schema",
                    0,
                    3650,
                    0),
            InputProperty.optionalString(
                    "outcome",
                    "Optional outcome filter: AUTO_REMEDIATED (fixed automatically), REMEDIATED_WITH_APPROVAL, "
                            + "HUMAN_REQUIRED (a human was paged or must approve), AUTO_CLOSED, CORRELATED, "
                            + "IN_PROGRESS, UNTRIAGED. Empty = all",
                    0,
                    32,
                    ""),
            InputProperty.optionalString(
                    "schema",
                    "Empty = operational incidents (public). An experiment schema name such as p8_p25 reads a "
                            + "recorded fault-injection experiment sample, not production",
                    0,
                    63,
                    ""),
            InputProperty.optionalInteger("limit", "Maximum incidents returned, 1 to 10. Default 5", 1, 10, 5),
            InputProperty.optionalBoolean(
                    "include_correlated",
                    "true also lists incidents merged into an ongoing fault (CORRELATED). Default false",
                    false));

    private final IntelligenceApiClient client;
    private final GrafanaLinks links;

    public IncidentListTool(IntelligenceApiClient client, String grafanaPublicUrl) {
        this.client = client;
        this.links = new GrafanaLinks(grafanaPublicUrl);
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Lists incidents recorded by Incident Intelligence with how each was handled: "
                + "AUTO_REMEDIATED, REMEDIATED_WITH_APPROVAL, HUMAN_REQUIRED, AUTO_CLOSED, CORRELATED. "
                + "Use for what incidents happened, what was fixed automatically, and what needed a human. "
                + "Each incident has dashboard_url and capture_evidence_args: "
                + "pass capture_evidence_args to capture_evidence for panel evidence images, "
                + "and call incident_detail for its trace_explore_url. Keep answers short. "
                + "Quote returned values and state the scope; do not invent incidents.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String schema = IncidentOutput.schemaOrOperational(arguments.string("schema"));
        String outcome = arguments.string("outcome");
        if (!outcome.isBlank() && !OUTCOMES.contains(outcome)) {
            throw new InvalidToolInputException("arguments.outcome: is not a supported outcome");
        }
        Map<String, List<String>> query = new LinkedHashMap<>();
        query.put("schema", List.of(schema));
        long days = IncidentOutput.windowDays(arguments.integer("days"), schema, 7);
        query.put("days", List.of(String.valueOf(days)));
        query.put("limit", List.of(String.valueOf(arguments.integer("limit"))));
        query.put("primary_only", List.of(String.valueOf(!arguments.booleanValue("include_correlated"))));
        if (!outcome.isBlank()) query.put("outcome", List.of(outcome));
        try {
            IntelligenceApiClient.Response response = client.get("/v1/incidents", query);
            if (response.status() != 200) return IncidentOutput.unavailable(response, "not_found");
            Map<String, Object> body = response.body();
            List<Map<String, Object>> incidents = new ArrayList<>();
            for (Object item : ApiFields.list(body, "items")) {
                if (item instanceof Map<?, ?> incident) incidents.add(IncidentOutput.summary(incident, links, false));
            }
            Map<String, Object> output = new LinkedHashMap<>();
            output.put("available", true);
            output.put("scope", IncidentOutput.scope(schema));
            output.put("schema", schema);
            output.put("since", ApiFields.text(body, "since"));
            output.put("total", ApiFields.number(body, "total"));
            output.put("outcome_counts", ApiFields.map(body, "outcome_counts"));
            output.put("incidents", incidents);
            if (ApiFields.number(body, "total") == 0) {
                if (IncidentOutput.OPERATIONAL_SCHEMA.equals(schema)) {
                    output.put(
                            "note",
                            "No operational incidents in this window. Recorded experiment samples can be read with the "
                                    + "schema argument: " + experimentSchemas());
                } else {
                    output.put("note", "No incidents in this window or filter for the selected schema.");
                }
            }
            return output;
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            return Map.of("available", false, "reason", "interrupted");
        } catch (Exception error) {
            return Map.of("available", false, "reason", "unreachable");
        }
    }

    /** 운영 범위가 비었을 때 에이전트가 고를 수 있는 실험 스키마 이름(Incident 많은 순 상위 8개). 조회 실패 시 빈 안내. */
    private String experimentSchemas() {
        try {
            IntelligenceApiClient.Response response = client.get("/v1/scopes", Map.of());
            if (response.status() != 200) return "unavailable";
            List<Map<?, ?>> scopes = new ArrayList<>();
            for (Object scope : ApiFields.list(response.body(), "scopes")) {
                if (scope instanceof Map<?, ?> entry && "EXPERIMENT".equals(ApiFields.text(entry, "kind"))) {
                    scopes.add(entry);
                }
            }
            scopes.sort((a, b) -> Long.compare(ApiFields.number(b, "incidents"), ApiFields.number(a, "incidents")));
            StringBuilder names = new StringBuilder();
            for (Map<?, ?> scope : scopes.stream().limit(8).toList()) {
                if (!names.isEmpty()) names.append(", ");
                names.append(ApiFields.text(scope, "schema"))
                        .append(" (")
                        .append(ApiFields.number(scope, "incidents"))
                        .append(" incidents)");
            }
            return names.isEmpty() ? "none" : names.toString();
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            return "unavailable";
        } catch (Exception error) {
            return "unavailable";
        }
    }
}
