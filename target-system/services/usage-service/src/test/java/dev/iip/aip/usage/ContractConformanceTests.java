package dev.iip.aip.usage;

import static dev.iip.aip.contracttesting.ContractEnumAssertions.assertEnumMatchesContract;

import dev.iip.aip.usage.reservation.domain.QuotaReservationStatus;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void quotaReservationStatusMatchesContract() {
        assertEnumMatchesContract(QuotaReservationStatus.class, "common.yaml", "QuotaReservationStatus");
    }
}
