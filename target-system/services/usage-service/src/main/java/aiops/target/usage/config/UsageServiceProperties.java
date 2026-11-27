package aiops.target.usage.config;

import java.time.Duration;
import java.util.Objects;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * usage-service 설정 ({@code aiops.target.usage-service.*}). 키 이름은 SSM 파라미터 {@code /aiops/target/usage-service/<key>}와 동일.
 *
 * @param dbMaxPoolSize HikariCP 최대 커넥션 수 ({@code spring.datasource.hikari.maximum-pool-size}에 연결)
 * @param reservationTtl 예약 만료까지의 시간
 * @param expirySweep 만료 예약 정리 작업 설정
 */
@ConfigurationProperties("aiops.target.usage-service")
public record UsageServiceProperties(int dbMaxPoolSize, Duration reservationTtl, ExpirySweep expirySweep) {

    public UsageServiceProperties {
        Objects.requireNonNull(expirySweep, "expirySweep must not be null");
    }

    /**
     * @param interval 정리 주기 (고정 지연, 첫 실행도 이 값 이후). 양수
     * @param batchSize 트랜잭션 1회 최대 처리 건수. 1 이상
     */
    public record ExpirySweep(Duration interval, int batchSize) {

        public ExpirySweep {
            Objects.requireNonNull(interval, "interval must not be null");
            if (interval.isZero() || interval.isNegative()) {
                throw new IllegalArgumentException("expiry-sweep.interval must be positive");
            }
            if (batchSize < 1) {
                throw new IllegalArgumentException("expiry-sweep.batch-size must be at least 1");
            }
        }
    }
}
