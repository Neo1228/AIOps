package aiops.target.llmgateway;

import static aiops.target.shared.contracttest.ContractEnumAssertions.assertEnumMatchesContract;
import static aiops.target.shared.contracttest.ContractEnumAssertions.assertPropertyEnumMatchesContract;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.llmgateway.invocation.domain.FinishReason;
import aiops.target.llmgateway.invocation.domain.InvocationStatus;
import aiops.target.llmgateway.invocation.domain.ModelMessageRole;
import aiops.target.llmgateway.web.ErrorCode;
import aiops.target.shared.contracttest.ContractSchemas;
import java.util.Arrays;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http 계약 enum의 일치 검증. */
class ContractConformanceTests {

    private static final String CONTRACT = "llm-gateway.openapi.yaml";

    @Test
    void invocationStatusMatchesContract() {
        assertEnumMatchesContract(InvocationStatus.class, "common.yaml", "InvocationStatus");
    }

    @Test
    void finishReasonMatchesContract() {
        assertPropertyEnumMatchesContract(FinishReason.class, CONTRACT, "ModelInvocation", "finish_reason");
    }

    @Test
    void modelMessageRoleMatchesContract() {
        assertPropertyEnumMatchesContract(ModelMessageRole.class, CONTRACT, "ModelMessage", "role");
    }

    @Test
    void errorCodesAreDeclaredInContract() {
        assertThat(ContractSchemas.load("common.yaml").enumValues("ErrorCode"))
                .containsAll(Arrays.stream(ErrorCode.values()).map(Enum::name).toList());
    }
}
