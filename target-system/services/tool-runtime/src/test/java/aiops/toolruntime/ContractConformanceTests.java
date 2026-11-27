package aiops.toolruntime;

import static aiops.contracttesting.ContractEnumAssertions.assertEnumMatchesContract;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.contracttesting.ContractSchemas;
import aiops.toolruntime.execution.domain.ToolExecutionStatus;
import aiops.toolruntime.support.ErrorCode;
import java.util.Arrays;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void toolExecutionStatusMatchesContract() {
        assertEnumMatchesContract(ToolExecutionStatus.class, "common.yaml", "InvocationStatus");
    }

    @Test
    void errorCodesAreDeclaredInContract() {
        assertThat(ContractSchemas.load("common.yaml").enumValues("ErrorCode"))
                .containsAll(Arrays.stream(ErrorCode.values()).map(Enum::name).toList());
    }
}
