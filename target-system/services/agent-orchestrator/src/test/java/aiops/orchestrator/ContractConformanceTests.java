package aiops.orchestrator;

import static aiops.contracttesting.ContractEnumAssertions.assertEnumMatchesContract;
import static aiops.contracttesting.ContractEnumAssertions.assertPropertyEnumMatchesContract;

import aiops.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.orchestrator.run.domain.AgentRunStatus;
import aiops.orchestrator.run.domain.AgentStepKind;
import aiops.orchestrator.run.domain.AgentStepStatus;
import aiops.orchestrator.run.domain.MessageRole;
import aiops.orchestrator.run.domain.ModelMessageRole;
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
    void agentRunIncompleteReasonMatchesContract() {
        assertEnumMatchesContract(AgentRunIncompleteReason.class, "common.yaml", "AgentRunIncompleteReason");
    }

    @Test
    void messageRoleMatchesContract() {
        assertEnumMatchesContract(MessageRole.class, "common.yaml", "MessageRole");
    }

    @Test
    void modelMessageRoleMatchesLlmGatewayContract() {
        assertPropertyEnumMatchesContract(ModelMessageRole.class, "llm-gateway.openapi.yaml", "ModelMessage", "role");
    }

    @Test
    void agentStepStatusMatchesContract() {
        assertEnumMatchesContract(AgentStepStatus.class, "common.yaml", "AgentStepStatus");
    }
}
