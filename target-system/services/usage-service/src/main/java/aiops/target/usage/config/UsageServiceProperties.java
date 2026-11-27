package aiops.target.usage.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * usage-service 설정 ({@code aiops.target.usage-service.*}). 키 이름은 SSM 파라미터 {@code /aiops/target/usage-service/<key>}와 동일.
 *
 * @param dbMaxPoolSize HikariCP 최대 커넥션 수 ({@code spring.datasource.hikari.maximum-pool-size}에 연결)
 * @param reservationTtl 예약 만료까지의 시간
 */
@ConfigurationProperties("aiops.target.usage-service")
public record UsageServiceProperties(int dbMaxPoolSize, Duration reservationTtl) {}
