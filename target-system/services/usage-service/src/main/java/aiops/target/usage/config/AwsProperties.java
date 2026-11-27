package aiops.target.usage.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * AWS SDK 클라이언트 공통 설정 ({@code aiops.target.aws.*}). Phase 0 대상: Floci SQS.
 *
 * @param region AWS 리전
 * @param endpointUrl AWS 엔드포인트 (Floci). 빈 값이면 SDK 기본 해석
 * @param connectTimeout SDK HTTP 연결 timeout
 */
@ConfigurationProperties("aiops.target.aws")
public record AwsProperties(String region, String endpointUrl, Duration connectTimeout) {}
