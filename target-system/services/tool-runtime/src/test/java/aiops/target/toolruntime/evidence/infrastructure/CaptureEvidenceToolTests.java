package aiops.target.toolruntime.evidence.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

class CaptureEvidenceToolTests {

    private HttpServer server;

    private URI start(int status, String body) throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/v1/captures", exchange -> {
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
            exchange.close();
        });
        server.start();
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
    }

    @AfterEach
    void stop() {
        if (server != null) server.stop(0);
    }

    private CaptureEvidenceTool tool(URI base) {
        return new CaptureEvidenceTool(base, "token", new ObjectMapper());
    }

    @Test
    void returnsCapturedUrls() throws Exception {
        URI base = start(201, """
                {"captured": true, "capture_id": "20261208T130000-abc-1", "generated_at": "2026-12-08T13:00:00Z",
                 "trace_id": "abc", "interval": "1m",
                 "metrics_url": "/v1/evidence/cap/metrics.png", "trace_url": "/v1/evidence/cap/trace.png"}
                """);
        CaptureEvidenceTool tool = tool(base);

        Map<String, Object> result = tool.execute(tool.inputSchema()
                .validate(Map.of(
                        "trace_id",
                        "cd782b1e7ebbd15a03fe3adfd306bb42",
                        "from",
                        "2026-12-08T22:00:00+09:00",
                        "to",
                        "2026-12-08T22:30:00+09:00")));

        assertThat(result)
                .containsEntry("captured", true)
                .containsEntry("metrics_url", "/v1/evidence/cap/metrics.png")
                .containsEntry("interval", "1m");
    }

    @Test
    void reportsServiceFailure() throws Exception {
        URI base = start(503, "{\"detail\":\"capture busy\"}");
        CaptureEvidenceTool tool = tool(base);

        Map<String, Object> result = tool.execute(tool.inputSchema()
                .validate(Map.of(
                        "trace_id",
                        "cd782b1e7ebbd15a03fe3adfd306bb42",
                        "from",
                        "2026-12-08T22:00:00+09:00",
                        "to",
                        "2026-12-08T22:30:00+09:00")));

        assertThat(result).containsEntry("captured", false).containsEntry("reason", "capture_status_503");
    }
}
