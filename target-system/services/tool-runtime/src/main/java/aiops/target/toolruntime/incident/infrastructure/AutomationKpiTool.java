package aiops.target.toolruntime.incident.infrastructure;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * {@code automation_kpi} 툴: 자동 처리율, 사람 개입, 사람 호출, MTTD, MTTR을 최근 N일 기준으로 조회한다 (ADR-0069).
 * 정답 데이터가 필요한 사람 호출 정밀도·오조치율은 계산하지 않는다.
 */
public final class AutomationKpiTool implements Tool {

    public static final ToolName NAME = new ToolName("automation_kpi");

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(
            InputProperty.optionalInteger(
                    "days",
                    "Look back this many days. 0 (default) = scope default: 30 for operational, whole record "
                            + "for an experiment schema",
                    0,
                    3650,
                    0),
            InputProperty.optionalString(
                    "schema",
                    "Empty = operational (public). An experiment schema name such as p8_p25 reads one recorded "
                            + "experiment sample",
                    0,
                    63,
                    ""),
            InputProperty.optionalBoolean(
                    "all_experiments",
                    "true sums every recorded experiment schema (p7_, p8_, p9_). An experiment sample, not an "
                            + "operational KPI",
                    false));

    private final IntelligenceApiClient client;

    public AutomationKpiTool(IntelligenceApiClient client) {
        this.client = client;
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Returns automation KPIs from Incident Intelligence: incidents, auto_verified, paged, "
                + "human_interventions, human_calls, rollbacks, auto_resolution_rate, mean_mttd_seconds, "
                + "mean_mttr_seconds. Same aggregation as make kpi. "
                + "Use for how well incident response is automated. Always state the scope and window. "
                + "Quote returned values; precision and wrong-action rate are not computed here.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String schema = IncidentOutput.schemaOrOperational(arguments.string("schema"));
        boolean all = Boolean.TRUE.equals(arguments.booleanValue("all_experiments"));
        Map<String, List<String>> query = new LinkedHashMap<>();
        long days = IncidentOutput.windowDays(arguments.integer("days"), all ? "all" : schema, 30);
        query.put("days", List.of(String.valueOf(days)));
        if (all) {
            query.put("all_experiments", List.of("true"));
        } else {
            query.put("schema", List.of(schema));
        }
        try {
            IntelligenceApiClient.Response response = client.get("/v1/kpi", query);
            if (response.status() != 200) return IncidentOutput.unavailable(response, "not_found");
            Map<String, Object> body = response.body();
            Map<String, Object> output = new LinkedHashMap<>();
            output.put("available", true);
            output.put("scope", all ? "experiment_sample_all" : IncidentOutput.scope(schema));
            List<?> schemas = ApiFields.list(body, "schemas");
            output.put("schema_count", schemas.size());
            if (schemas.size() <= 10) output.put("schemas", schemas);
            for (String field : new String[] {
                "since",
                "incidents",
                "auto_verified",
                "paged",
                "human_interventions",
                "human_calls",
                "rollbacks",
                "auto_resolution_rate",
                "mean_mttd_seconds",
                "mean_mttr_seconds",
                "not_computed"
            }) {
                output.put(field, body.get(field));
            }
            if (ApiFields.number(body, "incidents") == 0) {
                output.put(
                        "note", "No incidents in this scope and window; rates are 0 and means are null, not measured.");
            }
            return output;
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            return Map.of("available", false, "reason", "interrupted");
        } catch (Exception error) {
            return Map.of("available", false, "reason", "unreachable");
        }
    }
}
