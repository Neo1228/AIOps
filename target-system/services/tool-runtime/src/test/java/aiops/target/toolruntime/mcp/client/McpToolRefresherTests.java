package aiops.target.toolruntime.mcp.client;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.toolruntime.tool.domain.ToolRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import io.opentelemetry.api.OpenTelemetry;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class McpToolRefresherTests {

    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private final JsonMapper mapper = JsonMapper.builder().build();

    @Test
    void recordsRefreshDurationAndDiscoveredCount() {
        McpToolRefresher refresher = refresher(new McpRemoteTools(List.of(), mapper));

        refresher.refresh();

        assertThat(meterRegistry.get("mcp.tool.refresh.duration").timer().count())
                .isEqualTo(1);
        assertThat(meterRegistry.get("mcp.tool.discovered").summary().totalAmount())
                .isZero();
        assertThat(meterRegistry.get("mcp.tool.refresh.failures").counter().count())
                .isZero();
    }

    @Test
    void countsRequiredServerFailureAndKeepsPreviousTools() {
        McpRemoteTools remote = new McpRemoteTools(
                List.of(new McpClientProperties(
                        "unreachable",
                        URI.create("http://127.0.0.1:1/mcp"),
                        "mcp_unreachable_",
                        Duration.ofMillis(100),
                        true,
                        null)),
                mapper);
        McpToolRefresher refresher = refresher(remote);

        refresher.refresh();

        assertThat(meterRegistry.get("mcp.tool.refresh.failures").counter().count())
                .isEqualTo(1);
        assertThat(meterRegistry.get("mcp.tool.refresh.duration").timer().count())
                .isEqualTo(1);
        assertThat(meterRegistry.get("mcp.tool.discovered").summary().totalAmount())
                .isZero();
    }

    private McpToolRefresher refresher(McpRemoteTools remote) {
        return new McpToolRefresher(
                new ToolRegistry(List.of(), Duration.ofSeconds(1), Map.of()),
                remote,
                OpenTelemetry.noop().getTracer("test"),
                meterRegistry);
    }
}
