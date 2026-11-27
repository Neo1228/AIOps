package aiops.target.shared.web;

import static aiops.target.shared.contracttest.ContractEnumAssertions.assertEnumMatchesContract;

import org.junit.jupiter.api.Test;

/** 공통 오류 분류와 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void errorCategoryMatchesContract() {
        assertEnumMatchesContract(ErrorCategory.class, "common.yaml", "ErrorCategory");
    }
}
