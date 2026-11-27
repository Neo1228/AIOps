package aiops.target.orchestrator.config;

import aiops.target.orchestrator.agent.domain.AgentDefinitionRepository;
import aiops.target.orchestrator.run.application.AgentRunSaga;
import aiops.target.orchestrator.run.application.AgentRunService;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.HttpModelClient;
import aiops.target.orchestrator.run.infrastructure.HttpQuotaClient;
import aiops.target.orchestrator.run.infrastructure.HttpToolClient;
import aiops.target.orchestrator.run.infrastructure.SsmParameterStore;
import java.net.URI;
import java.time.Clock;
import java.util.Optional;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.transaction.support.TransactionOperations;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.SsmClientBuilder;

/**
 * 유스케이스 조립: 하위 서비스별 HTTP 클라이언트(격벽), SSM 클라이언트, 저장소 포트 구현(JDBC), 트랜잭션, 시계.
 *
 * <p>시간 설정: 시작 시 SSM {@code /aiops/target/agent-orchestrator/<key>} 1회 조회, 실패·부재·해석 불가 시 {@code aip.*} 대체값 (ADR-0008).
 */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(AgentOrchestratorProperties.class)
public class AgentOrchestratorConfiguration {

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    SsmClient ssmClient(AgentOrchestratorProperties properties) {
        AgentOrchestratorProperties.Aws aws = properties.aws();
        SsmClientBuilder builder = SsmClient.builder()
                .region(Region.of(aws.region()))
                .httpClientBuilder(Apache5HttpClient.builder()
                        .maxConnections(2)
                        .connectionTimeout(aws.connectTimeout())
                        .socketTimeout(properties.parameterStore().callTimeout()))
                .overrideConfiguration(
                        c -> c.apiCallTimeout(properties.parameterStore().callTimeout()));
        if (aws.endpointUrl() != null && !aws.endpointUrl().isBlank()) {
            builder.endpointOverride(URI.create(aws.endpointUrl()));
        }
        return builder.build();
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
                timeouts.resolve("usage-service-read-timeout", service.readTimeout()));
    }

    @Bean
    HttpModelClient modelClient(AgentOrchestratorProperties properties, ParameterStoreTimeouts timeouts) {
        AgentOrchestratorProperties.Service service = properties.downstream().llmGateway();
        return new HttpModelClient(
                service.baseUrl(),
                service.connectTimeout(),
                timeouts.resolve("llm-gateway-read-timeout", service.readTimeout()));
    }

    @Bean
    HttpToolClient toolClient(AgentOrchestratorProperties properties, ParameterStoreTimeouts timeouts) {
        AgentOrchestratorProperties.Service service = properties.downstream().toolRuntime();
        return new HttpToolClient(
                service.baseUrl(),
                service.connectTimeout(),
                timeouts.resolve("tool-runtime-read-timeout", service.readTimeout()));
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
            ParameterStoreTimeouts timeouts) {
        return new AgentRunSaga(
                agents,
                runs,
                quotaClient,
                modelClient,
                toolClient,
                transactionOperations,
                clock,
                timeouts.resolve("agent-run-timeout", properties.agentRun().timeout()));
    }

    @Bean
    AgentRunService agentRunService(
            AgentRunRepository runs,
            HttpQuotaClient quotaClient,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new AgentRunService(runs, quotaClient, transactionOperations, clock);
    }
}
