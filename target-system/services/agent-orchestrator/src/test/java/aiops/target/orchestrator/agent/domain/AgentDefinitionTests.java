package aiops.target.orchestrator.agent.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.AgentId;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentDefinitionTests {

    private static AgentDefinition definition(List<String> tools, int maxSteps) {
        return new AgentDefinition(
                new AgentId(UUID.randomUUID()),
                "assistant",
                "aiops-chat-small",
                "be brief",
                tools,
                maxSteps,
                256,
                4000);
    }

    @Test
    void allowsOnlyListedTools() {
        AgentDefinition agent = definition(List.of("calculator", "current_time"), 6);

        assertThat(agent.allowsTool("calculator")).isTrue();
        assertThat(agent.allowsTool("knowledge_search")).isFalse();
    }

    @Test
    void rejectsInvalidLimitsAndToolNames() {
        assertThatThrownBy(() -> definition(List.of(), 0)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> definition(List.of("Calculator"), 1)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new AgentDefinition(
                        new AgentId(UUID.randomUUID()), " ", "aiops-chat-small", "p", List.of(), 1, 1, 1))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new AgentDefinition(
                        new AgentId(UUID.randomUUID()), "a", "aiops-chat-small", "p", List.of(), 1, 1, 0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
