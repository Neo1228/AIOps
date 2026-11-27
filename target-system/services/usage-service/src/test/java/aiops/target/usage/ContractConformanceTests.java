package aiops.target.usage;

import static aiops.target.shared.contracttest.ContractEnumAssertions.assertEnumMatchesContract;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.shared.contracttest.ContractSchemas;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.web.ErrorCode;
import java.util.Arrays;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void quotaReservationStatusMatchesContract() {
        assertEnumMatchesContract(QuotaReservationStatus.class, "common.yaml", "QuotaReservationStatus");
    }

    @Test
    void errorCodesAreDeclaredInContract() {
        assertThat(ContractSchemas.load("common.yaml").enumValues("ErrorCode"))
                .containsAll(Arrays.stream(ErrorCode.values()).map(Enum::name).toList());
    }
}
