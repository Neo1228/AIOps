package aiops.target.orchestrator.agent.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.OrchestratorDatabaseTest;
import aiops.target.orchestrator.agent.domain.AgentId;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;

@OrchestratorDatabaseTest
class JdbcAgentDefinitionRepositoryTests {

    @Autowired
    JdbcAgentDefinitionRepository agents;

    @Test
    void seedAgentsAreAvailable() {
        assertThat(agents.findById(new AgentId(UUID.fromString("00000000-0000-4000-8000-000000000101"))))
                .hasValueSatisfying(agent -> {
                    assertThat(agent.name()).isEqualTo("assistant-basic");
                    assertThat(agent.model()).isEqualTo("aiops-chat-small");
                    assertThat(agent.allowedTools())
                            .containsExactly(
                                    "calculator",
                                    "knowledge_search",
                                    "current_time",
                                    "mcp_catalog_catalog_search",
                                    "mcp_catalog_service_status",
                                    "mcp_catalog_service_list",
                                    "mcp_catalog_service_history",
                                    "latest_evidence",
                                    "capture_evidence",
                                    "infra_metrics",
                                    "incident_list",
                                    "incident_detail",
                                    "automation_kpi");
                    assertThat(agent.maxSteps()).isEqualTo(10);
                    assertThat(agent.systemPrompt()).contains("Batch independent tool calls in one turn");
                    assertThat(agent.reservedTokens()).isEqualTo(4000);
                });
        assertThat(agents.findById(new AgentId(UUID.fromString("00000000-0000-4000-8000-000000000102"))))
                .hasValueSatisfying(agent -> {
                    assertThat(agent.name()).isEqualTo("assistant-plain");
                    assertThat(agent.allowedTools()).isEmpty();
                    assertThat(agent.maxSteps()).isEqualTo(1);
                });
    }

    @Test
    void unknownAgentIsEmpty() {
        assertThat(agents.findById(new AgentId(UUID.randomUUID()))).isEmpty();
    }
}
