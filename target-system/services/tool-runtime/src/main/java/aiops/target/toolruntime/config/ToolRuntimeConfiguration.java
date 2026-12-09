package aiops.target.toolruntime.config;

import aiops.target.toolruntime.calculator.infrastructure.CalculatorTool;
import aiops.target.toolruntime.calculator.infrastructure.ExpressionBatchTool;
import aiops.target.toolruntime.evidence.infrastructure.CaptureEvidenceTool;
import aiops.target.toolruntime.evidence.infrastructure.InfraMetricsTool;
import aiops.target.toolruntime.evidence.infrastructure.LatestEvidenceTool;
import aiops.target.toolruntime.execution.application.BatchToolExecutionService;
import aiops.target.toolruntime.execution.application.ToolExecutionService;
import aiops.target.toolruntime.execution.infrastructure.LettuceRedisIdempotencyCommands;
import aiops.target.toolruntime.execution.infrastructure.RedisIdempotencyStore;
import aiops.target.toolruntime.incident.infrastructure.AutomationKpiTool;
import aiops.target.toolruntime.incident.infrastructure.IncidentDetailTool;
import aiops.target.toolruntime.incident.infrastructure.IncidentListTool;
import aiops.target.toolruntime.incident.infrastructure.IntelligenceApiClient;
import aiops.target.toolruntime.knowledge.domain.KnowledgeIndex;
import aiops.target.toolruntime.knowledge.infrastructure.ClasspathKnowledgeDocumentSource;
import aiops.target.toolruntime.knowledge.infrastructure.KnowledgeSearchTool;
import aiops.target.toolruntime.mcp.application.McpPromptService;
import aiops.target.toolruntime.mcp.application.McpResourceService;
import aiops.target.toolruntime.mcp.application.McpSubscriptionService;
import aiops.target.toolruntime.mcp.application.McpToolService;
import aiops.target.toolruntime.mcp.client.McpRemoteTools;
import aiops.target.toolruntime.observation.TracedTool;
import aiops.target.toolruntime.time.infrastructure.CurrentTimeTool;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolName;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import io.micrometer.core.instrument.MeterRegistry;
import io.opentelemetry.api.trace.Tracer;
import java.time.Clock;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import tools.jackson.databind.ObjectMapper;

/** 유스케이스 조립: 툴 구현(허용 목록), 레지스트리, 실행 스레드 풀, 멱등 기록, 시계, 설정값 주입. */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(ToolRuntimeProperties.class)
public class ToolRuntimeConfiguration {

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    CalculatorTool calculatorTool() {
        return new CalculatorTool();
    }

    @Bean
    ExpressionBatchTool expressionBatchTool() {
        return new ExpressionBatchTool();
    }

    @Bean
    KnowledgeSearchTool knowledgeSearchTool() {
        ClasspathKnowledgeDocumentSource source =
                new ClasspathKnowledgeDocumentSource(ClasspathKnowledgeDocumentSource.DEFAULT_LOCATION);
        return new KnowledgeSearchTool(KnowledgeIndex.build(source.loadDocuments()));
    }

    @Bean
    CurrentTimeTool currentTimeTool(Clock clock) {
        return new CurrentTimeTool(clock);
    }

    @Bean
    LatestEvidenceTool latestEvidenceTool(ToolRuntimeProperties properties) {
        return new LatestEvidenceTool(java.net.URI.create(properties.evidenceBaseUrl()));
    }

    @Bean
    InfraMetricsTool infraMetricsTool(
            ToolRuntimeProperties properties, tools.jackson.databind.ObjectMapper objectMapper) {
        return new InfraMetricsTool(java.net.URI.create(properties.prometheusBaseUrl()), objectMapper);
    }

    @Bean
    CaptureEvidenceTool captureEvidenceTool(
            ToolRuntimeProperties properties, tools.jackson.databind.ObjectMapper objectMapper) {
        return new CaptureEvidenceTool(
                java.net.URI.create(properties.captureBaseUrl()), properties.captureToken(), objectMapper);
    }

    @Bean
    IntelligenceApiClient intelligenceApiClient(
            ToolRuntimeProperties properties, tools.jackson.databind.ObjectMapper objectMapper) {
        return new IntelligenceApiClient(
                java.net.URI.create(properties.intelligenceBaseUrl()), properties.intelligenceToken(), objectMapper);
    }

    @Bean
    IncidentListTool incidentListTool(IntelligenceApiClient client, ToolRuntimeProperties properties) {
        return new IncidentListTool(client, properties.grafanaPublicUrl());
    }

    @Bean
    IncidentDetailTool incidentDetailTool(IntelligenceApiClient client, ToolRuntimeProperties properties) {
        return new IncidentDetailTool(client, properties.grafanaPublicUrl());
    }

    @Bean
    AutomationKpiTool automationKpiTool(IntelligenceApiClient client) {
        return new AutomationKpiTool(client);
    }

    /** 등록 대상 = {@link Tool} 빈 전부 (허용 목록). 실행 span·지표는 장식으로 부착 (ADR-0011). */
    @Bean
    ToolRegistry toolRegistry(
            List<Tool> tools,
            McpRemoteTools mcpRemoteTools,
            ToolRuntimeProperties properties,
            Tracer tracer,
            MeterRegistry meterRegistry) {
        ToolRegistry registry = new ToolRegistry(
                TracedTool.traced(tools, tracer, meterRegistry),
                properties.defaultToolTimeout(),
                toolTimeouts(properties.toolTimeouts()));
        registry.replaceRemote(TracedTool.traced(mcpRemoteTools.discover(), tracer, meterRegistry));
        return registry;
    }

    /**
     * 툴 실행 스레드 풀: 고정 크기 플랫폼 스레드, 유한 대기열(대기 시간은 실행 timeout에 포함). 포화 시 제출 거절
     * ({@link ThreadPoolExecutor.AbortPolicy}) → {@code 503 UPSTREAM_UNAVAILABLE}.
     */
    /** 일괄 실행 전용 스레드 풀. 툴 실행 풀과 분리해 일괄 작업이 실행 슬롯을 기다리며 교착되지 않게 한다. */
    @Bean(destroyMethod = "shutdownNow")
    ExecutorService batchToolExecutor(ToolRuntimeProperties properties) {
        int threads = properties.batchThreads();
        return new ThreadPoolExecutor(
                threads,
                threads,
                0,
                TimeUnit.MILLISECONDS,
                new LinkedBlockingQueue<>(),
                Thread.ofPlatform().name("tool-batch-", 1).daemon(true).factory(),
                new ThreadPoolExecutor.AbortPolicy());
    }

    @Bean(destroyMethod = "shutdownNow")
    ExecutorService toolExecutor(ToolRuntimeProperties properties) {
        int threads = properties.executionThreads();
        return new ThreadPoolExecutor(
                threads,
                threads,
                0,
                TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(properties.executionQueueCapacity()),
                Thread.ofPlatform().name("tool-execution-", 1).daemon(true).factory(),
                new ThreadPoolExecutor.AbortPolicy());
    }

    @Bean
    BatchToolExecutionService batchToolExecutionService(
            ToolExecutionService toolExecutionService, ExecutorService batchToolExecutor) {
        return new BatchToolExecutionService(toolExecutionService, batchToolExecutor);
    }

    @Bean(destroyMethod = "close")
    LettuceRedisIdempotencyCommands redisIdempotencyCommands(ToolRuntimeProperties properties) {
        return new LettuceRedisIdempotencyCommands(properties.redisUri());
    }

    @Bean
    RedisHealthIndicator redisHealthIndicator(LettuceRedisIdempotencyCommands commands) {
        return new RedisHealthIndicator(commands);
    }

    @Bean
    ToolExecutionService toolExecutionService(
            ToolRegistry toolRegistry,
            ExecutorService toolExecutor,
            Clock clock,
            ToolRuntimeProperties properties,
            LettuceRedisIdempotencyCommands redisCommands,
            tools.jackson.databind.ObjectMapper objectMapper) {
        return new ToolExecutionService(
                toolRegistry,
                new RedisIdempotencyStore(
                        redisCommands, objectMapper, properties.idempotencyTtl(), properties.idempotencyPrefix()),
                toolExecutor,
                clock);
    }

    @Bean(destroyMethod = "shutdownNow")
    ExecutorService mcpDiscoveryExecutor(ToolRuntimeProperties properties) {
        int threads = properties.mcpDiscoveryThreads();
        return new ThreadPoolExecutor(
                threads,
                threads,
                0,
                TimeUnit.MILLISECONDS,
                new LinkedBlockingQueue<>(),
                Thread.ofPlatform().name("mcp-discovery-", 1).daemon(true).factory(),
                new ThreadPoolExecutor.AbortPolicy());
    }

    @Bean
    McpRemoteTools mcpRemoteTools(
            ToolRuntimeProperties properties, ObjectMapper objectMapper, ExecutorService mcpDiscoveryExecutor) {
        return new McpRemoteTools(properties.mcpClients(), objectMapper, mcpDiscoveryExecutor);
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

    static Map<ToolName, Duration> toolTimeouts(Map<String, Duration> configured) {
        Map<ToolName, Duration> timeouts = new LinkedHashMap<>();
        configured.forEach((name, timeout) -> timeouts.put(new ToolName(name), timeout));
        return timeouts;
    }
}
