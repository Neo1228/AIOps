package aiops.usage;

import static aiops.contracttesting.ContractEnumAssertions.assertEnumMatchesContract;

import aiops.usage.reservation.domain.QuotaReservationStatus;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void quotaReservationStatusMatchesContract() {
        assertEnumMatchesContract(QuotaReservationStatus.class, "common.yaml", "QuotaReservationStatus");
    }
}
