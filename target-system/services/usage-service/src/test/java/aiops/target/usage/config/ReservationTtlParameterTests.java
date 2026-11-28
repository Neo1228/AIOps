package aiops.target.usage.config;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.shared.ssm.SsmParameterStore;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.model.GetParameterRequest;
import software.amazon.awssdk.services.ssm.model.GetParameterResponse;
import software.amazon.awssdk.services.ssm.model.Parameter;
import software.amazon.awssdk.services.ssm.model.ParameterNotFoundException;

/** 예약 유효 시간: 기동 시 SSM 값 우선, 부재·해석 불가·조회 비활성 시 애플리케이션 속성. */
class ReservationTtlParameterTests {

    private static final Duration FALLBACK = Duration.ofMinutes(5);

    private final Map<String, String> parameters = new HashMap<>();
    private final SsmClient ssm = new SsmClient() {
        @Override
        public GetParameterResponse getParameter(GetParameterRequest request) {
            String value = parameters.get(request.name());
            if (value == null) {
                throw ParameterNotFoundException.builder().message("not found").build();
            }
            return GetParameterResponse.builder()
                    .parameter(Parameter.builder()
                            .name(request.name())
                            .value(value)
                            .build())
                    .build();
        }

        @Override
        public String serviceName() {
            return SERVICE_NAME;
        }

        @Override
        public void close() {}
    };

    @Test
    void usesParameterStoreValueAtStartup() {
        parameters.put(UsageServiceConfiguration.RESERVATION_TTL_PARAMETER, "6m");

        assertThat(UsageServiceConfiguration.reservationTtl(FALLBACK, Optional.of(new SsmParameterStore(ssm))))
                .isEqualTo(Duration.ofMinutes(6));
    }

    @Test
    void fallsBackWhenParameterIsMissingInvalidOrStoreDisabled() {
        assertThat(UsageServiceConfiguration.reservationTtl(FALLBACK, Optional.of(new SsmParameterStore(ssm))))
                .isEqualTo(FALLBACK);
        parameters.put(UsageServiceConfiguration.RESERVATION_TTL_PARAMETER, "300");
        assertThat(UsageServiceConfiguration.reservationTtl(FALLBACK, Optional.of(new SsmParameterStore(ssm))))
                .isEqualTo(FALLBACK);
        assertThat(UsageServiceConfiguration.reservationTtl(FALLBACK, Optional.empty()))
                .isEqualTo(FALLBACK);
    }
}
