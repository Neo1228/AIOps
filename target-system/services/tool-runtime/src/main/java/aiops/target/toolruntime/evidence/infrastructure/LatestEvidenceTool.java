package aiops.target.toolruntime.evidence.infrastructure;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * {@code latest_evidence} 툴: 최근 인프라 증거 manifest의 이미지 경로. 채팅 UI가 Markdown 이미지로 렌더링한다.
 *
 * <p>증거 생성은 {@code make evidence-capture}가 담당하고, 이 툴은 조회만 한다. chat-api 장애·증거 부재는
 * {@code available=false}로 반환해 에이전트가 근거 부족을 숨기지 않게 한다.
 */
public final class LatestEvidenceTool implements Tool {

    public static final ToolName NAME = new ToolName("latest_evidence");
    private static final Pattern TEXT_FIELD = Pattern.compile("\"([a-z_]+)\"\\s*:\\s*\"([^\"]*)\"");
    private static final InputSchema INPUT_SCHEMA = InputSchema.of(
            InputProperty.optionalString("from", "ISO-8601 lower bound. Example: 2026-12-08T13:00:00Z", 1, 40, ""),
            InputProperty.optionalString("to", "ISO-8601 upper bound. Example: 2026-12-08T14:00:00Z", 1, 40, ""));

    private final URI baseUrl;
    private final HttpClient client;

    public LatestEvidenceTool(URI baseUrl) {
        this.baseUrl = baseUrl;
        this.client =
                HttpClient.newBuilder().connectTimeout(Duration.ofMillis(500)).build();
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Returns the latest infrastructure evidence image paths in an optional ISO-8601 time range. "
                + "Use the returned metrics_url and trace_url paths verbatim as Markdown images. Do not invent hosts or paths.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        try {
            String from = arguments.string("from");
            String to = arguments.string("to");
            StringBuilder path = new StringBuilder("/v1/evidence/latest");
            if (!from.isBlank() || !to.isBlank()) {
                path.append('?');
                if (!from.isBlank()) path.append("from=").append(encode(from));
                if (!to.isBlank()) {
                    if (path.charAt(path.length() - 1) != '?') path.append('&');
                    path.append("to=").append(encode(to));
                }
            }
            HttpRequest request = HttpRequest.newBuilder(baseUrl.resolve(path.toString()))
                    .timeout(Duration.ofSeconds(2))
                    .GET()
                    .build();
            HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) return Map.of("available", false, "reason", "no_evidence");
            String text = response.body();
            Map<String, Object> output = new LinkedHashMap<>();
            output.put("available", true);
            for (String field : new String[] {"generated_at", "trace_id", "metrics_url", "trace_url"}) {
                output.put(field, field(text, field));
            }
            return output;
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            return Map.of("available", false, "reason", "interrupted");
        } catch (Exception error) {
            return Map.of("available", false, "reason", "unreachable");
        }
    }

    private static String encode(String value) {
        return URLEncoder.encode(value, StandardCharsets.UTF_8);
    }

    private static String field(String text, String name) {
        Matcher matcher = TEXT_FIELD.matcher(text);
        while (matcher.find()) {
            if (matcher.group(1).equals(name)) return matcher.group(2);
        }
        return "";
    }
}
