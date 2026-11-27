package aiops.orchestrator;

import static aiops.contracttesting.ContractEnumAssertions.assertEnumMatchesContract;

import aiops.orchestrator.run.domain.AgentRunStatus;
import aiops.orchestrator.run.domain.AgentStepKind;
import aiops.orchestrator.run.domain.AgentStepStatus;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void agentRunStatusMatchesContract() {
        assertEnumMatchesContract(AgentRunStatus.class, "common.yaml", "AgentRunStatus");
    }

    @Test
    void agentStepKindMatchesContract() {
        assertEnumMatchesContract(AgentStepKind.class, "common.yaml", "AgentStepKind");
    }

    @Test
    void agentStepStatusMatchesContract() {
        assertEnumMatchesContract(AgentStepStatus.class, "common.yaml", "AgentStepStatus");
    }
}
