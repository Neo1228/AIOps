package aiops.target.toolruntime.evidence.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class LatestEvidenceToolTests {

    private HttpServer server;

    private URI start(int status, String body) throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/v1/evidence/latest", exchange -> {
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

    @Test
    void returnsLatestManifestFields() throws Exception {
        URI base = start(200, """
                {"generated_at": "2026-12-08T00:00:00Z", "trace_id": "abc",
                 "metrics_url": "/v1/evidence/2026-12-08/metrics.png",
                 "trace_url": "/v1/evidence/2026-12-08/trace.png"}
                """);

        Map<String, Object> result = new LatestEvidenceTool(base)
                .execute(new LatestEvidenceTool(base).inputSchema().validate(Map.of()));

        assertThat(result)
                .containsEntry("available", true)
                .containsEntry("trace_id", "abc")
                .containsEntry("metrics_url", "/v1/evidence/2026-12-08/metrics.png");
    }

    @Test
    void forwardsIsoRange() throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        java.util.concurrent.atomic.AtomicReference<String> query = new java.util.concurrent.atomic.AtomicReference<>();
        server.createContext("/v1/evidence/latest", exchange -> {
            query.set(exchange.getRequestURI().getQuery());
            byte[] bytes =
                    "{\"generated_at\":\"2026-12-08T00:00:00Z\",\"trace_id\":\"a\"}".getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, bytes.length);
            exchange.getResponseBody().write(bytes);
            exchange.close();
        });
        server.start();
        LatestEvidenceTool tool = new LatestEvidenceTool(
                URI.create("http://127.0.0.1:" + server.getAddress().getPort()));

        tool.execute(tool.inputSchema().validate(Map.of("from", "2026-12-08T00:00:00Z", "to", "2026-12-08T01:00:00Z")));

        assertThat(query.get()).contains("from=2026-12-08T00:00:00Z").contains("to=2026-12-08T01:00:00Z");
    }

    @Test
    void reportsMissingEvidence() throws Exception {
        URI base = start(404, "");

        Map<String, Object> result = new LatestEvidenceTool(base)
                .execute(new LatestEvidenceTool(base).inputSchema().validate(Map.of()));

        assertThat(result).containsEntry("available", false).containsEntry("reason", "no_evidence");
    }
}
