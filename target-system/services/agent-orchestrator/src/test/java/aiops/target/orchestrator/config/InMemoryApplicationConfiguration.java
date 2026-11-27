package aiops.target.orchestrator.config;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.agent.infrastructure.InMemoryAgentDefinitionRepository;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.application.AgentRunSaga;
import aiops.target.orchestrator.run.application.AgentRunService;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.RecordingModelClient;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.orchestrator.run.infrastructure.RecordingToolClient;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;

/** API slice 테스트용 유스케이스 조립: 메모리 저장소, Recording 하위 클라이언트, 고정 시계. */
@TestConfiguration(proxyBeanMethods = false)
public class InMemoryApplicationConfiguration {

    public static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    public static final AgentId AGENT_ID = new AgentId(UUID.fromString("00000000-0000-4000-8000-000000000101"));

    @Bean
    InMemoryAgentDefinitionRepository inMemoryAgentDefinitionRepository() {
        InMemoryAgentDefinitionRepository agents = new InMemoryAgentDefinitionRepository();
        agents.put(new AgentDefinition(
                AGENT_ID, "assistant-basic", "aiops-chat-small", "be brief", List.of("calculator"), 6, 256, 4000));
        return agents;
    }

    @Bean
    InMemoryAgentRunRepository inMemoryAgentRunRepository() {
        return new InMemoryAgentRunRepository();
    }

    @Bean
    RecordingQuotaClient recordingQuotaClient() {
        return new RecordingQuotaClient();
    }

    @Bean
    RecordingModelClient recordingModelClient() {
        return new RecordingModelClient();
    }

    @Bean
    RecordingToolClient recordingToolClient() {
        return new RecordingToolClient();
    }

    @Bean
    FixedClock fixedClock() {
        return new FixedClock(NOW);
    }

    @Bean
    AgentRunSaga agentRunSaga(
            InMemoryAgentDefinitionRepository agents,
            InMemoryAgentRunRepository runs,
            RecordingQuotaClient quota,
            RecordingModelClient models,
            RecordingToolClient tools,
            FixedClock clock) {
        return new AgentRunSaga(
                agents, runs, quota, models, tools, new InMemoryTransactions(runs), clock, Duration.ofSeconds(20));
    }

    @Bean
    AgentRunService agentRunService(InMemoryAgentRunRepository runs, RecordingQuotaClient quota, FixedClock clock) {
        return new AgentRunService(runs, quota, new InMemoryTransactions(runs), clock);
    }
}
