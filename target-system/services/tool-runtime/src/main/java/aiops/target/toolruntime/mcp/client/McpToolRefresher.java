package aiops.target.toolruntime.mcp.client;

import aiops.target.toolruntime.observation.TracedTool;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import io.micrometer.core.instrument.MeterRegistry;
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

    public McpToolRefresher(
            ToolRegistry registry, McpRemoteTools remoteTools, Tracer tracer, MeterRegistry meterRegistry) {
        this.registry = registry;
        this.remoteTools = remoteTools;
        this.tracer = tracer;
        this.meterRegistry = meterRegistry;
    }

    @Scheduled(fixedDelayString = "${aiops.target.tool-runtime.mcp-refresh-interval:60s}")
    public void refresh() {
        try {
            List<Tool> discovered = TracedTool.traced(remoteTools.discover(), tracer, meterRegistry);
            registry.replaceRemote(discovered);
        } catch (RuntimeException e) {
            log.warn("mcp tool refresh failed; keeping previous tools", e);
        }
    }
}
