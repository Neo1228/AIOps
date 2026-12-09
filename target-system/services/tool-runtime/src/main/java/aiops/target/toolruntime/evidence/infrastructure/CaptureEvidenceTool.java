package aiops.target.toolruntime.evidence.infrastructure;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import tools.jackson.databind.ObjectMapper;

/**
 * {@code capture_evidence} 툴: evidence-capture 서비스에 Grafana·Tempo 캡처를 요청하고 이미지 URL을 반환한다.
 *
 * <p>캡처는 실제 브라우저 작업이므로 30초까지 기다린다. 서비스 오류·시간 초과는 {@code captured=false}로
 * 반환해 에이전트가 캡처 성공을 가장하지 않게 한다 (ADR-0063).
 */
public final class CaptureEvidenceTool implements Tool {

    public static final ToolName NAME = new ToolName("capture_evidence");
    private static final Pattern TEXT_FIELD = Pattern.compile("\"([a-z_]+)\"\\s*:\\s*\"([^\"]*)\"");
    private static final InputSchema INPUT_SCHEMA = InputSchema.of(
            InputProperty.requiredString(
                    "trace_id", "32 lowercase hex trace ID. Example: cd782b1e7ebbd15a03fe3adfd306bb42", 32, 32),
            InputProperty.requiredString(
                    "from", "ISO-8601 start with offset. Example: 2026-12-08T22:00:00+09:00", 20, 40),
            InputProperty.requiredString("to", "ISO-8601 end with offset. Example: 2026-12-08T22:30:00+09:00", 20, 40),
            InputProperty.optionalString("interval", "Grafana query interval. Example: 1m, 5m", 2, 8, "1m"),
            InputProperty.optionalInteger(
                    "panel_id",
                    "Grafana panel ID. 4=p95 latency, 3=error rate, 6=DB active, 7=DB pending, 8=DB timeout",
                    1,
                    30,
                    4),
            InputProperty.optionalString("dashboard_uid", "Grafana dashboard UID", 1, 64, "aiops-target-system"));

    private final URI baseUrl;
    private final String token;
    private final ObjectMapper objectMapper;

    public CaptureEvidenceTool(URI baseUrl, String token, ObjectMapper objectMapper) {
        this.baseUrl = baseUrl;
        this.token = token;
        this.objectMapper = objectMapper;
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Captures a real Grafana panel and Tempo trace for a time range. "
                + "Dashboards: aiops-target-system (2 request, 3 error, 4 p95, 6 DB active, 7 DB pending, 8 DB timeout, 10 model p95, 11 model calls, 12 tokens, 13 agent p95, 15 tool p95, 17-19 SQS), "
                + "aiops-postgres (1 connections, 2 size, 3 tuples, 4 cache hit), aiops-logs (1 logs), aiops-spanmetrics (1 calls, 2 p95, 3 top spans, 4 non-OK), aiops-traces (1 trace search). "
                + "Returns panel_title, panel_description, panel_observation, dashboard_url, trace_explore_url, metrics_url, and trace_url. "
                + "Use only when the user asks to capture evidence, not to query existing evidence.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        try {
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("trace_id", arguments.string("trace_id"));
            body.put("from", arguments.string("from"));
            body.put("to", arguments.string("to"));
            body.put("interval", arguments.string("interval"));
            body.put("panel_id", arguments.integer("panel_id"));
            body.put("dashboard_uid", arguments.string("dashboard_uid"));
            HttpURLConnection connection =
                    (HttpURLConnection) baseUrl.resolve("/v1/captures").toURL().openConnection();
            connection.setRequestMethod("POST");
            connection.setConnectTimeout(800);
            connection.setReadTimeout(60_000);
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            if (!token.isBlank()) connection.setRequestProperty("Authorization", "Bearer " + token);
            byte[] payload = objectMapper.writeValueAsBytes(body);
            connection.setFixedLengthStreamingMode(payload.length);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(payload);
            }
            int status = connection.getResponseCode();
            if (status != 201) {
                connection.disconnect();
                return Map.of("captured", false, "reason", "capture_status_" + status);
            }
            String text;
            try (InputStream input = connection.getInputStream()) {
                text = new String(input.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            } finally {
                connection.disconnect();
            }
            Map<String, Object> output = new LinkedHashMap<>();
            output.put("captured", true);
            for (String field : new String[] {
                "capture_id",
                "generated_at",
                "trace_id",
                "interval",
                "dashboard_uid",
                "dashboard_url",
                "trace_explore_url",
                "panel_title",
                "panel_description",
                "panel_observation",
                "trace_observation",
                "metrics_url",
                "trace_url"
            }) {
                output.put(field, field(text, field));
            }
            return output;
        } catch (Exception error) {
            return Map.of("captured", false, "reason", "unreachable");
        }
    }

    private static String field(String text, String name) {
        Matcher matcher = TEXT_FIELD.matcher(text);
        while (matcher.find()) {
            if (matcher.group(1).equals(name)) return matcher.group(2);
        }
        return "";
    }
}
