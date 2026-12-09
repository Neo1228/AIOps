package aiops.target.toolruntime.incident.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.Tool;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

class IncidentToolsTests {

    private static final String GRAFANA = "http://127.0.0.1:13000";
    private static final String TRACE = "7af0ec2cd29b743699cf8c48721ad484";
    private static final String INCIDENT = "12deed83-607a-4b46-bce5-0ce4aa744d51";

    private static final String LIST_BODY = """
            {"schema":"p8_p25","since":"2026-12-01T00:00:00Z","total":1,"limit":10,
             "outcome_counts":{"AUTO_REMEDIATED":1,"CORRELATED":7},
             "items":[{"incident_id":"%s","schema":"p8_p25","detected_at":"2026-12-07T08:10:06.035580Z",
               "first_alert_at":"2026-12-07T08:09:45Z","outcome":"AUTO_REMEDIATED",
               "root_cause":"llm-provider POST /v1/chat/completions timeout","root_service":"llm-provider",
               "alert_count":2,"triage":{"action":"REMEDIATE","reason":"NEW_SIGNATURE"},
               "remediation":{"runbook":"raise-provider-timeout-chain","level":3,"state":"VERIFIED",
                 "confidence":"STRONG","novelty":"NEW","reason":"SIGNALS_NORMAL",
                 "finished_at":"2026-12-07T08:13:04.792415Z"},
               "human_interventions":0,"rollbacks":0,"correlated_to":null,"repeat_of":null,
               "trace_id":"%s",
               "evidence_window":{"from":"2026-12-07T08:04:45Z","to":"2026-12-07T08:18:04.792415Z"}}]}
            """.formatted(INCIDENT, TRACE);

    private static final String DETAIL_BODY = LIST_BODY
                    .substring(LIST_BODY.indexOf("\"items\":[") + 9, LIST_BODY.lastIndexOf("]}"))
                    .replaceFirst("}\\s*$", "")
            + ",\"timeline_truncated\":false,\"timeline\":["
            + "{\"at\":\"2026-12-07T08:09:45Z\",\"kind\":\"ALERT\",\"name\":\"TIMEOUT\",\"actor\":\"watch\","
            + "\"human\":false,\"service\":\"chat-api\",\"reason\":\"TIMEOUT\",\"detail\":{\"value\":30.66}},"
            + "{\"at\":\"2026-12-07T08:11:37Z\",\"kind\":\"REMEDIATION\",\"name\":\"EXECUTING\","
            + "\"actor\":\"operator\",\"human\":true,\"service\":null,\"reason\":\"APPROVED\","
            + "\"detail\":{\"note\":\"" + "x".repeat(400) + "\"}}]}";

    private HttpServer server;
    private final List<String> requestUris = new ArrayList<>();
    private final List<String> authorizations = new ArrayList<>();

    private IntelligenceApiClient serve(Map<String, String> bodiesByPath, int status, String token) throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            requestUris.add(exchange.getRequestURI().toString());
            authorizations.add(String.valueOf(exchange.getRequestHeaders().getFirst("Authorization")));
            String body = bodiesByPath.getOrDefault(exchange.getRequestURI().getPath(), "{}");
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
            exchange.close();
        });
        server.start();
        return new IntelligenceApiClient(
                URI.create("http://127.0.0.1:" + server.getAddress().getPort()), token, new ObjectMapper());
    }

    @AfterEach
    void stop() {
        if (server != null) server.stop(0);
    }

    private static Map<String, Object> run(Tool tool, Map<String, Object> input) {
        return tool.execute(tool.inputSchema().validate(input));
    }

    @Test
    void incidentListReturnsOutcomeAndEvidenceLinksPerIncident() throws Exception {
        IncidentListTool tool = new IncidentListTool(serve(Map.of("/v1/incidents", LIST_BODY), 200, "secret"), GRAFANA);

        Map<String, Object> result = run(tool, Map.of("schema", "p8_p25"));

        assertThat(result)
                .containsEntry("available", true)
                .containsEntry("scope", "experiment_sample")
                .containsEntry("schema", "p8_p25")
                .containsEntry("total", 1L);
        assertThat(result.get("outcome_counts").toString()).contains("AUTO_REMEDIATED=1", "CORRELATED=7");
        @SuppressWarnings("unchecked")
        Map<String, Object> incident = ((List<Map<String, Object>>) result.get("incidents")).get(0);
        assertThat(incident)
                .containsEntry("incident_id", INCIDENT)
                .containsEntry("outcome", "AUTO_REMEDIATED")
                .containsEntry("detected_at_kst", "2026-12-07T17:10:06.035580+09:00")
                .containsEntry("triage", "REMEDIATE (NEW_SIGNATURE)")
                .containsEntry("human_interventions", 0L)
                .containsEntry("trace_id", TRACE);
        assertThat(incident.get("remediation").toString())
                .contains("runbook=raise-provider-timeout-chain", "level=3", "state=VERIFIED");
        long from = Instant.parse("2026-12-07T08:04:45Z").toEpochMilli();
        long to = Instant.parse("2026-12-07T08:18:04.792415Z").toEpochMilli();
        assertThat(incident.get("dashboard_url"))
                .isEqualTo(GRAFANA + "/d/aiops-target-system?orgId=1&from=" + from + "&to=" + to);
        assertThat(incident).doesNotContainKey("trace_explore_url");
        assertThat(incident.get("capture_evidence_args"))
                .isEqualTo("trace_id=" + TRACE + ", from=2026-12-07T08:04:45Z, to=2026-12-07T08:18:04.792415Z, "
                        + "dashboard_uid=aiops-target-system");
        assertThat(authorizations).containsOnly("Bearer secret");
    }

    @Test
    void incidentListSendsFiltersAndHidesCorrelatedByDefault() throws Exception {
        IncidentListTool tool = new IncidentListTool(serve(Map.of("/v1/incidents", LIST_BODY), 200, ""), GRAFANA);

        run(tool, Map.of("days", 14, "outcome", "HUMAN_REQUIRED", "limit", 5));
        run(tool, Map.of("include_correlated", true));

        assertThat(requestUris.get(0))
                .contains("schema=public", "days=14", "limit=5", "primary_only=true", "outcome=HUMAN_REQUIRED");
        assertThat(requestUris.get(1)).contains("primary_only=false", "days=7").doesNotContain("outcome=");
        assertThat(authorizations).containsOnly("null");
    }

    @Test
    void incidentListWithoutIncidentsExplainsExperimentSamples() throws Exception {
        String empty = "{\"schema\":\"public\",\"since\":\"2026-12-02T00:00:00Z\",\"total\":0,\"limit\":10,"
                + "\"outcome_counts\":{},\"items\":[]}";
        String scopes = "{\"scopes\":[{\"schema\":\"public\",\"kind\":\"OPERATIONAL\",\"incidents\":0},"
                + "{\"schema\":\"p8_p9\",\"kind\":\"EXPERIMENT\",\"incidents\":31},"
                + "{\"schema\":\"p8_p25\",\"kind\":\"EXPERIMENT\",\"incidents\":9}]}";
        IncidentListTool tool =
                new IncidentListTool(serve(Map.of("/v1/incidents", empty, "/v1/scopes", scopes), 200, ""), GRAFANA);

        Map<String, Object> result = run(tool, Map.of());

        assertThat(result).containsEntry("scope", "operational").containsEntry("total", 0L);
        assertThat(result.get("incidents")).isEqualTo(List.of());
        assertThat(String.valueOf(result.get("note")))
                .contains("p8_p9 (31 incidents), p8_p25 (9 incidents)", "schema argument")
                .doesNotContain("public");
    }

    @Test
    void incidentListEmptyExperimentSampleSuggestsLongerWindow() throws Exception {
        String empty = "{\"schema\":\"p8_p9\",\"since\":\"2026-12-02T00:00:00Z\",\"total\":0,\"limit\":10,"
                + "\"outcome_counts\":{},\"items\":[]}";
        IncidentListTool tool = new IncidentListTool(serve(Map.of("/v1/incidents", empty), 200, ""), GRAFANA);

        Map<String, Object> result = run(tool, Map.of("schema", "p8_p9"));

        assertThat(String.valueOf(result.get("note"))).contains("selected schema");
        assertThat(requestUris.get(0)).contains("days=3650");
        assertThat(requestUris).hasSize(1);
    }

    @Test
    void incidentListRejectsUnsupportedOutcomeAndSchemaName() throws Exception {
        IncidentListTool tool = new IncidentListTool(serve(Map.of(), 200, ""), GRAFANA);

        assertThatThrownBy(() -> run(tool, Map.of("outcome", "FIXED")))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessageContaining("arguments.outcome");
        assertThatThrownBy(() -> run(tool, Map.of("schema", "public; drop")))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessageContaining("arguments.schema");
        assertThat(requestUris).isEmpty();
    }

    @Test
    void incidentListMapsErrorsToExplicitReasons() throws Exception {
        IncidentListTool notFound = new IncidentListTool(
                serve(Map.of("/v1/incidents", "{\"detail\":\"unknown schema: nope\"}"), 404, ""), GRAFANA);
        assertThat(run(notFound, Map.of("schema", "nope")))
                .containsEntry("available", false)
                .containsEntry("reason", "unknown_schema");
        server.stop(0);

        IncidentListTool unauthorized = new IncidentListTool(serve(Map.of(), 401, ""), GRAFANA);
        assertThat(run(unauthorized, Map.of())).containsEntry("reason", "intelligence_unauthorized");
        server.stop(0);

        IncidentListTool down = new IncidentListTool(serve(Map.of(), 503, ""), GRAFANA);
        assertThat(run(down, Map.of())).containsEntry("reason", "analysis_database_unavailable");

        IncidentListTool unreachable = new IncidentListTool(
                new IntelligenceApiClient(URI.create("http://127.0.0.1:1"), "", new ObjectMapper()), GRAFANA);
        assertThat(run(unreachable, Map.of())).containsEntry("available", false).containsEntry("reason", "unreachable");
    }

    @Test
    void incidentDetailReturnsTimelineWithHumanMarkerAndTruncatedDetail() throws Exception {
        IncidentDetailTool tool =
                new IncidentDetailTool(serve(Map.of("/v1/incidents/" + INCIDENT, DETAIL_BODY), 200, ""), GRAFANA);

        Map<String, Object> result = run(tool, Map.of("incident_id", INCIDENT, "schema", "p8_p25"));

        assertThat(result).containsEntry("available", true).containsEntry("scope", "experiment_sample");
        Map<?, ?> incident = (Map<?, ?>) result.get("incident");
        long from = Instant.parse("2026-12-07T08:04:45Z").toEpochMilli();
        long to = Instant.parse("2026-12-07T08:18:04.792415Z").toEpochMilli();
        String explore = String.valueOf(incident.get("trace_explore_url"));
        assertThat(explore).startsWith(GRAFANA + "/explore?orgId=1&left=%7B%22datasource%22");
        assertThat(URLDecoder.decode(explore.substring(explore.indexOf("left=") + 5), StandardCharsets.UTF_8))
                .isEqualTo("{\"datasource\":{\"type\":\"tempo\",\"uid\":\"tempo\"},\"queries\":[{\"refId\":\"A\","
                        + "\"query\":\"" + TRACE + "\",\"queryType\":\"traceId\"}],\"range\":{\"from\":\"" + from
                        + "\",\"to\":\"" + to + "\"}}");
        assertThat(String.valueOf(incident.get("capture_evidence_args"))).contains("trace_id=" + TRACE);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> timeline = (List<Map<String, Object>>) result.get("timeline");
        assertThat(timeline).hasSize(2);
        assertThat(timeline.get(0))
                .containsEntry("kind", "ALERT")
                .containsEntry("service", "chat-api")
                .doesNotContainKey("human");
        assertThat(timeline.get(1))
                .containsEntry("actor", "operator")
                .containsEntry("human", true)
                .containsEntry("reason", "APPROVED");
        assertThat(String.valueOf(timeline.get(1).get("detail"))).hasSize(241).endsWith("…");
        assertThat(result).containsEntry("timeline_truncated", false);
        assertThat(requestUris.get(0)).isEqualTo("/v1/incidents/" + INCIDENT + "?schema=p8_p25");
    }

    @Test
    void incidentDetailRejectsNonUuidAndReportsMissingIncident() throws Exception {
        IncidentDetailTool tool = new IncidentDetailTool(
                serve(Map.of("/v1/incidents/" + INCIDENT, "{\"detail\":\"unknown incident: x\"}"), 404, ""), GRAFANA);

        assertThatThrownBy(() -> run(tool, Map.of("incident_id", "../v1/kpi-aaaaaaaaaaaaaaaaaaaaaaaaaaaa")))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessageContaining("arguments.incident_id");
        assertThat(run(tool, Map.of("incident_id", INCIDENT.toUpperCase(java.util.Locale.ROOT))))
                .containsEntry("available", false)
                .containsEntry("reason", "incident_not_found");
    }

    @Test
    void automationKpiReturnsApiValuesAndNotComputedMetrics() throws Exception {
        String kpi = "{\"schemas\":[\"p8_p25\"],\"since\":\"2016-12-11T06:05:21Z\",\"incidents\":9,"
                + "\"auto_verified\":2,\"paged\":0,\"human_interventions\":0,\"human_calls\":0,\"rollbacks\":0,"
                + "\"auto_resolution_rate\":0.2222,\"mean_mttd_seconds\":20.977,\"mean_mttr_seconds\":137.571,"
                + "\"not_computed\":[\"human_call_precision\",\"wrong_auto_action_rate\"]}";
        AutomationKpiTool tool = new AutomationKpiTool(serve(Map.of("/v1/kpi", kpi), 200, ""));

        Map<String, Object> result = run(tool, Map.of("schema", "p8_p25", "days", 3650));

        assertThat(result)
                .containsEntry("scope", "experiment_sample")
                .containsEntry("incidents", 9)
                .containsEntry("auto_verified", 2)
                .containsEntry("mean_mttr_seconds", 137.571)
                .containsEntry("schema_count", 1)
                .doesNotContainKey("note");
        assertThat(result.get("not_computed").toString()).contains("human_call_precision");
        assertThat(requestUris.get(0)).isEqualTo("/v1/kpi?days=3650&schema=p8_p25");
    }

    @Test
    void automationKpiSumsExperimentsAndFlagsEmptyScope() throws Exception {
        String empty = "{\"schemas\":[\"public\"],\"since\":\"2026-11-09T00:00:00Z\",\"incidents\":0,"
                + "\"auto_verified\":0,\"paged\":0,\"human_interventions\":0,\"human_calls\":0,\"rollbacks\":0,"
                + "\"auto_resolution_rate\":0.0,\"mean_mttd_seconds\":null,\"mean_mttr_seconds\":null,"
                + "\"not_computed\":[]}";
        AutomationKpiTool tool = new AutomationKpiTool(serve(Map.of("/v1/kpi", empty), 200, ""));

        Map<String, Object> operational = run(tool, Map.of());
        Map<String, Object> all = run(tool, Map.of("all_experiments", true));

        assertThat(operational).containsEntry("scope", "operational").containsEntry("mean_mttd_seconds", null);
        assertThat(String.valueOf(operational.get("note"))).contains("not measured");
        assertThat(all).containsEntry("scope", "experiment_sample_all");
        assertThat(requestUris.get(0)).isEqualTo("/v1/kpi?days=30&schema=public");
        assertThat(requestUris.get(1)).isEqualTo("/v1/kpi?days=3650&all_experiments=true");
    }
}
