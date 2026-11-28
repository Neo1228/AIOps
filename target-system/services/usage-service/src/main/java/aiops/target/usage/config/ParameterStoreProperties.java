package aiops.target.usage.config;

import java.time.Duration;
import java.util.Objects;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * SSM Parameter Store 주기 조회 설정 ({@code aiops.target.parameter-store.*}).
 *
 * @param enabled 조회 활성 여부. 비활성이면 애플리케이션 속성 값 유지
 * @param callTimeout SSM 조회 1회 소켓·호출 상한
 * @param refreshInterval 조회 주기 (고정 지연, 첫 조회도 이 값 이후). 양수
 */
@ConfigurationProperties("aiops.target.parameter-store")
public record ParameterStoreProperties(boolean enabled, Duration callTimeout, Duration refreshInterval) {

    public ParameterStoreProperties {
        Objects.requireNonNull(callTimeout, "callTimeout must not be null");
        Objects.requireNonNull(refreshInterval, "refreshInterval must not be null");
        if (refreshInterval.isZero() || refreshInterval.isNegative()) {
            throw new IllegalArgumentException("parameter-store.refresh-interval must be positive");
        }
    }
}
