package aiops.target.toolruntime.config;

import aiops.target.toolruntime.calculator.infrastructure.CalculatorTool;
import aiops.target.toolruntime.calculator.infrastructure.ExpressionBatchTool;
import aiops.target.toolruntime.execution.application.BatchToolExecutionService;
import aiops.target.toolruntime.execution.application.ToolExecutionService;
import aiops.target.toolruntime.execution.infrastructure.InMemoryIdempotencyStore;
import aiops.target.toolruntime.knowledge.domain.KnowledgeIndex;
import aiops.target.toolruntime.knowledge.infrastructure.ClasspathKnowledgeDocumentSource;
import aiops.target.toolruntime.knowledge.infrastructure.KnowledgeSearchTool;
import aiops.target.toolruntime.mcp.application.McpPromptService;
import aiops.target.toolruntime.mcp.application.McpResourceService;
import aiops.target.toolruntime.mcp.application.McpSubscriptionService;
import aiops.target.toolruntime.mcp.application.McpToolService;
import aiops.target.toolruntime.time.infrastructure.CurrentTimeTool;
import aiops.target.toolruntime.tool.domain.RecordingTool;
import aiops.target.toolruntime.tool.domain.ToolName;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;

/**
 * API slice 테스트용 유스케이스 조립: 실제 툴 4종 + 테스트 대역 툴({@code slow}: timeout 초과, {@code broken}: 내부 오류), 고정 시계,
 * 메모리 멱등 기록.
 */
@TestConfiguration(proxyBeanMethods = false)
public class InMemoryApplicationConfiguration {

    public static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    public static final Duration TIMEOUT = Duration.ofMillis(200);

    @Bean
    ToolRegistry toolRegistry() {
        Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);
        return new ToolRegistry(
                List.of(
                        new CalculatorTool(),
                        new ExpressionBatchTool(),
                        new KnowledgeSearchTool(KnowledgeIndex.build(
                                new ClasspathKnowledgeDocumentSource(ClasspathKnowledgeDocumentSource.DEFAULT_LOCATION)
                                        .loadDocuments())),
                        new CurrentTimeTool(clock),
                        RecordingTool.delayed("slow", Duration.ofSeconds(10)),
                        RecordingTool.failing("broken", new IllegalStateException("bug"))),
                Duration.ofSeconds(1),
                Map.of(new ToolName("slow"), TIMEOUT));
    }

    @Bean(destroyMethod = "shutdownNow")
    ExecutorService toolExecutor() {
        return Executors.newFixedThreadPool(4);
    }

    @Bean(destroyMethod = "shutdownNow")
    ExecutorService batchToolExecutor() {
        return Executors.newFixedThreadPool(2);
    }

    @Bean
    BatchToolExecutionService batchToolExecutionService(
            ToolExecutionService toolExecutionService, ExecutorService batchToolExecutor) {
        return new BatchToolExecutionService(toolExecutionService, batchToolExecutor);
    }

    @Bean
    McpToolService mcpToolService(ToolRegistry toolRegistry, ToolExecutionService toolExecutionService) {
        return new McpToolService(toolRegistry, toolExecutionService);
    }

    @Bean
    McpSubscriptionService mcpSubscriptionService() {
        return new McpSubscriptionService();
    }

    @Bean
    McpPromptService mcpPromptService() {
        return new McpPromptService();
    }

    @Bean
    McpResourceService mcpResourceService() {
        return new McpResourceService(
                new ClasspathKnowledgeDocumentSource(ClasspathKnowledgeDocumentSource.DEFAULT_LOCATION)
                        .loadDocuments());
    }

    @Bean
    ToolExecutionService toolExecutionService(ToolRegistry toolRegistry, ExecutorService toolExecutor) {
        return new ToolExecutionService(
                toolRegistry,
                new InMemoryIdempotencyStore(1_000, Duration.ofMinutes(10)),
                toolExecutor,
                Clock.fixed(NOW, ZoneOffset.UTC));
    }
}
