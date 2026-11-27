package aiops.target.orchestrator;

import static aiops.target.shared.contracttest.ContractEnumAssertions.assertEnumMatchesContract;
import static aiops.target.shared.contracttest.ContractEnumAssertions.assertPropertyEnumMatchesContract;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStepKind;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.ModelFinishReason;
import aiops.target.orchestrator.run.domain.ModelMessageRole;
import aiops.target.orchestrator.web.ErrorCode;
import aiops.target.shared.contracttest.ContractSchemas;
import java.util.Arrays;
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
    void errorCodesAreDeclaredInContract() {
        assertThat(ContractSchemas.load("common.yaml").enumValues("ErrorCode"))
                .containsAll(Arrays.stream(ErrorCode.values()).map(Enum::name).toList());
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
    void modelFinishReasonMatchesLlmGatewayContract() {
        assertPropertyEnumMatchesContract(
                ModelFinishReason.class, "llm-gateway.openapi.yaml", "ModelInvocation", "finish_reason");
    }

    @Test
    void agentStepStatusMatchesContract() {
        assertEnumMatchesContract(AgentStepStatus.class, "common.yaml", "AgentStepStatus");
    }
}
