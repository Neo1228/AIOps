package aiops.target.toolruntime.mcp.client;

import aiops.target.toolruntime.observation.TracedTool;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.DistributionSummary;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import io.opentelemetry.api.trace.Tracer;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** 주기적으로 외부 MCP 서버 툴 목록을 다시 읽어 레지스트리의 원격 툴을 교체한다. 실패 시 기존 목록 유지. */
@Component
public class McpToolRefresher {

    private static final Logger log = LoggerFactory.getLogger(McpToolRefresher.class);

    private final ToolRegistry registry;
    private final McpRemoteTools remoteTools;
    private final Tracer tracer;
    private final MeterRegistry meterRegistry;
    private final Timer refreshTimer;
    private final Counter refreshFailures;
    private final DistributionSummary discoveredTools;

    public McpToolRefresher(
            ToolRegistry registry, McpRemoteTools remoteTools, Tracer tracer, MeterRegistry meterRegistry) {
        this.registry = registry;
        this.remoteTools = remoteTools;
        this.tracer = tracer;
        this.meterRegistry = meterRegistry;
        this.refreshTimer = Timer.builder("mcp.tool.refresh.duration")
                .description("외부 MCP 툴 발견·레지스트리 교체 지연")
                .publishPercentileHistogram()
                .register(meterRegistry);
        this.refreshFailures = Counter.builder("mcp.tool.refresh.failures")
                .description("외부 MCP 툴 발견 실패 횟수")
                .register(meterRegistry);
        this.discoveredTools = DistributionSummary.builder("mcp.tool.discovered")
                .description("발견한 외부 MCP 툴 수")
                .register(meterRegistry);
    }

    @Scheduled(fixedDelayString = "${aiops.target.tool-runtime.mcp-refresh-interval:60s}")
    public void refresh() {
        Timer.Sample sample = Timer.start(meterRegistry);
        try {
            List<Tool> discovered = TracedTool.traced(remoteTools.discover(), tracer, meterRegistry);
            registry.replaceRemote(discovered);
            discoveredTools.record(discovered.size());
        } catch (RuntimeException e) {
            refreshFailures.increment();
            log.warn("mcp tool refresh failed; keeping previous tools", e);
        } finally {
            sample.stop(refreshTimer);
        }
    }
}
