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

class InfraMetricsToolTests {

    private HttpServer server;

    private URI start(String body) throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/v1/query", exchange -> {
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, bytes.length);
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
    void returnsPresetValues() throws Exception {
        URI base = start("""
                {"status":"success","data":{"resultType":"vector","result":[
                  {"metric":{"pool":"usage-db"},"value":[1,"3"]},
                  {"metric":{"pool":"chat-db"},"value":[1,"0"]}
                ]}}
                """);
        InfraMetricsTool tool = new InfraMetricsTool(base, new ObjectMapper());

        Map<String, Object> result = tool.execute(tool.inputSchema().validate(Map.of("preset", "db_pool_active")));

        assertThat(result).containsEntry("available", true).containsEntry("preset", "db_pool_active");
        assertThat(result.get("items").toString()).contains("usage-db").contains("3.00 connections");
    }

    @Test
    void rejectsUnknownPreset() {
        InfraMetricsTool tool = new InfraMetricsTool(URI.create("http://127.0.0.1:1"), new ObjectMapper());

        assertThat(tool.execute(tool.inputSchema().validate(Map.of("preset", "unknown"))))
                .containsEntry("available", false)
                .containsEntry("reason", "unknown_preset");
    }
}
