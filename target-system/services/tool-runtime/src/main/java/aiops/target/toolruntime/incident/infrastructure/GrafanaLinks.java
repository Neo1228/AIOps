package aiops.target.toolruntime.incident.infrastructure;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.Instant;

/**
 * Incident 근거 구간의 Grafana 링크. evidence-capture의 {@code public_trace_url}과 같은 Tempo Explore 형식이며,
 * 대시보드 링크는 구간 전체 보기({@code /d/<uid>})다.
 */
final class GrafanaLinks {

    static final String DASHBOARD_UID = "aiops-target-system";

    private final String publicBaseUrl;

    GrafanaLinks(String publicBaseUrl) {
        this.publicBaseUrl =
                publicBaseUrl.endsWith("/") ? publicBaseUrl.substring(0, publicBaseUrl.length() - 1) : publicBaseUrl;
    }

    String dashboardUrl(String from, String to) {
        return publicBaseUrl + "/d/" + DASHBOARD_UID + "?orgId=1&from=" + millis(from) + "&to=" + millis(to);
    }

    String traceExploreUrl(String traceId, String from, String to) {
        String left = "{\"datasource\":{\"type\":\"tempo\",\"uid\":\"tempo\"},"
                + "\"queries\":[{\"refId\":\"A\",\"query\":\"" + traceId + "\",\"queryType\":\"traceId\"}],"
                + "\"range\":{\"from\":\"" + millis(from) + "\",\"to\":\"" + millis(to) + "\"}}";
        return publicBaseUrl + "/explore?orgId=1&left=" + URLEncoder.encode(left, StandardCharsets.UTF_8);
    }

    private static long millis(String instant) {
        return Instant.parse(instant).toEpochMilli();
    }
}
