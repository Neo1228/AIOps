package aiops.target.orchestrator.config;

import aiops.target.orchestrator.agent.domain.AgentDefinitionRepository;
import aiops.target.orchestrator.observation.ObservedAgentRunSaga;
import aiops.target.orchestrator.observation.OutcomeUnknownRunsGauge;
import aiops.target.orchestrator.observation.TracedModelClient;
import aiops.target.orchestrator.observation.TracedToolClient;
import aiops.target.orchestrator.run.api.AgentRunReconciler;
import aiops.target.orchestrator.run.application.AgentRunReconciliation;
import aiops.target.orchestrator.run.application.AgentRunSaga;
import aiops.target.orchestrator.run.application.AgentRunService;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.infrastructure.HttpModelClient;
import aiops.target.orchestrator.run.infrastructure.HttpQuotaClient;
import aiops.target.orchestrator.run.infrastructure.HttpToolClient;
import aiops.target.orchestrator.summary.application.SummarizeConversation;
import aiops.target.shared.ssm.SsmClients;
import aiops.target.shared.ssm.SsmParameterStore;
import io.micrometer.core.instrument.MeterRegistry;
import io.opentelemetry.api.trace.Tracer;
import java.time.Clock;
import java.time.Duration;
import java.util.Optional;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.SchedulingConfigurer;
import org.springframework.scheduling.config.FixedDelayTask;
import org.springframework.transaction.support.TransactionOperations;
import software.amazon.awssdk.services.ssm.SsmClient;

/**
 * 유스케이스 조립: 하위 서비스별 HTTP 클라이언트(격벽), SSM 클라이언트, 저장소 포트 구현(JDBC), 트랜잭션, 시계.
 *
 * <p>시간 설정: 시작 시 SSM {@code /aiops/target/agent-orchestrator/<key>} 조회 후 5초 주기 갱신, 실패·부재·해석 불가 시 마지막 값(시작 시 {@code aip.*} 대체값) 유지 (ADR-0020).
 */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(AgentOrchestratorProperties.class)
@EnableScheduling
public class AgentOrchestratorConfiguration {

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    SsmClient ssmClient(AgentOrchestratorProperties properties) {
        AgentOrchestratorProperties.Aws aws = properties.aws();
        return SsmClients.create(
                aws.region(),
                aws.endpointUrl(),
                aws.connectTimeout(),
                properties.parameterStore().callTimeout());
    }

    @Bean
    ParameterStoreTimeouts parameterStoreTimeouts(AgentOrchestratorProperties properties, SsmClient ssmClient) {
        return new ParameterStoreTimeouts(
                properties.parameterStore().enabled()
                        ? Optional.of(new SsmParameterStore(ssmClient))
                        : Optional.empty());
    }

    @Bean
    HttpQuotaClient quotaClient(AgentOrchestratorProperties properties, ParameterStoreTimeouts timeouts) {
        AgentOrchestratorProperties.Service service = properties.downstream().usageService();
        return new HttpQuotaClient(
                service.baseUrl(),
                service.connectTimeout(),
                timeouts.supplier("usage-service-read-timeout", service.readTimeout()));
    }

    @Bean
    HttpModelClient modelClient(AgentOrchestratorProperties properties, ParameterStoreTimeouts timeouts) {
        AgentOrchestratorProperties.Service service = properties.downstream().llmGateway();
        return new HttpModelClient(
                service.baseUrl(),
                service.connectTimeout(),
                timeouts.supplier("llm-gateway-read-timeout", service.readTimeout()));
    }

    @Bean
    HttpToolClient toolClient(AgentOrchestratorProperties properties, ParameterStoreTimeouts timeouts) {
        AgentOrchestratorProperties.Service service = properties.downstream().toolRuntime();
        return new HttpToolClient(
                service.baseUrl(),
                service.connectTimeout(),
                timeouts.supplier("tool-runtime-read-timeout", service.readTimeout()));
    }

    @Bean
    AgentRunSaga agentRunSaga(
            AgentDefinitionRepository agents,
            AgentRunRepository runs,
            HttpQuotaClient quotaClient,
            HttpModelClient modelClient,
            HttpToolClient toolClient,
            TransactionOperations transactionOperations,
            Clock clock,
            AgentOrchestratorProperties properties,
            ParameterStoreTimeouts timeouts,
            Tracer tracer,
            MeterRegistry meterRegistry) {
        // GenAI span·지표: 장식(decorator)·하위 클래스로 부착, 사가 동작 동일 (ADR-0011)
        return new ObservedAgentRunSaga(
                agents,
                runs,
                quotaClient,
                new TracedModelClient(modelClient, tracer, meterRegistry),
                new TracedToolClient(toolClient, tracer, meterRegistry),
                transactionOperations,
                clock,
                timeouts.resolve("agent-run-timeout", properties.agentRun().timeout()),
                tracer,
                meterRegistry);
    }

    @Bean
    SummarizeConversation summarizeConversation(
            ModelClient modelClient,
            QuotaClient quotaClient,
            Clock clock,
            @Value("${aiops.target.agent-orchestrator.summary.model:aiops-chat-small}") String model,
            @Value("${aiops.target.agent-orchestrator.summary.max-output-tokens:512}") int maxOutputTokens,
            @Value("${aiops.target.agent-orchestrator.summary.timeout:20s}") Duration timeout) {
        return new SummarizeConversation(modelClient, quotaClient, clock, model, maxOutputTokens, timeout);
    }

    @Bean
    AgentRunService agentRunService(
            AgentRunRepository runs,
            HttpQuotaClient quotaClient,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new AgentRunService(runs, quotaClient, transactionOperations, clock);
    }

    @Bean
    AgentRunReconciliation agentRunReconciliation(
            AgentRunRepository runs,
            HttpQuotaClient quotaClient,
            TransactionOperations transactionOperations,
            Clock clock,
            AgentOrchestratorProperties properties) {
        return new AgentRunReconciliation(
                runs,
                quotaClient,
                transactionOperations,
                clock,
                properties.agentOrchestrator().reconcile().after());
    }

    @Bean
    AgentRunReconciler agentRunReconciler(AgentRunReconciliation reconciliation, MeterRegistry meterRegistry) {
        return new AgentRunReconciler(reconciliation, meterRegistry);
    }

    /** 결과 미확인 Run 수 게이지 (수집 시 DB 조회, 캐시 최대 5s). */
    @Bean
    OutcomeUnknownRunsGauge outcomeUnknownRunsGauge(AgentRunRepository runs, Clock clock, MeterRegistry meterRegistry) {
        return new OutcomeUnknownRunsGauge(runs, clock, OutcomeUnknownRunsGauge.DEFAULT_MAX_AGE, meterRegistry);
    }

    /** 대사 주기 등록. 첫 실행 지연 = 간격 (기동 직후·테스트 컨텍스트 실행 시간 안 실행 없음). */
    @Bean
    SchedulingConfigurer agentRunReconciliationSchedule(
            AgentRunReconciler reconciler, AgentOrchestratorProperties properties) {
        Duration interval = properties.agentOrchestrator().reconcile().interval();
        return registrar -> registrar.addFixedDelayTask(new FixedDelayTask(reconciler::reconcile, interval, interval));
    }
}
