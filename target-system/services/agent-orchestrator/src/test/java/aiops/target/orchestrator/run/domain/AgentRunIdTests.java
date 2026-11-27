package aiops.target.orchestrator.run.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentRunIdTests {

    @Test
    void rejectsNullValue() {
        assertThatThrownBy(() -> new AgentRunId(null)).isInstanceOf(NullPointerException.class);
    }

    @Test
    void generatesDistinctIds() {
        assertThat(AgentRunId.newId()).isNotEqualTo(AgentRunId.newId());
    }

    @Test
    void comparesByValue() {
        UUID value = UUID.randomUUID();

        assertThat(new AgentRunId(value)).isEqualTo(new AgentRunId(value));
        assertThat(new AgentRunId(value)).hasToString(value.toString());
    }
}
