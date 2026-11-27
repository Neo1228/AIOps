package aiops.target.llmgateway.config;

import java.net.URI;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * llm-gateway 설정 ({@code aiops.target.*}). timeout 키는 SSM 파라미터 {@code /aiops/target/llm-gateway/<key>}와 대응.
 *
 * @param downstream 하위 호출 설정
 * @param usageEvents ModelUsageRecorded 발행 설정
 * @param aws AWS SDK 클라이언트 공통 설정 (Floci 엔드포인트)
 * @param parameterStore SSM Parameter Store 조회 설정
 * @param idempotency 멱등 키 기록 설정
 */
@ConfigurationProperties("aiops.target")
public record LlmGatewayProperties(
        Downstream downstream,
        UsageEvents usageEvents,
        Aws aws,
        ParameterStore parameterStore,
        Idempotency idempotency) {

    /** @param llmProvider LLM 제공자 호출 설정 */
    public record Downstream(LlmProvider llmProvider) {}

    /**
     * @param baseUrl 제공자 base URL
     * @param connectTimeout 연결 timeout
     * @param readTimeout 요청 전체 상한(연결·응답 수신) 대체값. SSM 값 조회 실패·부재·해석 불가 시 적용
     */
    public record LlmProvider(URI baseUrl, Duration connectTimeout, Duration readTimeout) {}

    /**
     * @param queueName 발행 대상 SQS 큐 이름
     * @param sendTimeout 발행 1회 전체 상한 (SDK 재시도 포함)
     */
    public record UsageEvents(String queueName, Duration sendTimeout) {}

    /**
     * @param region AWS 리전
     * @param endpointUrl AWS 엔드포인트 (Floci). 빈 값이면 SDK 기본 해석
     * @param connectTimeout SDK HTTP 연결 timeout
     */
    public record Aws(String region, String endpointUrl, Duration connectTimeout) {}

    /**
     * @param enabled 시작 시 SSM 조회 여부. false면 대체값만 적용 (테스트용)
     * @param callTimeout SSM 호출 1회 전체 상한
     */
    public record ParameterStore(boolean enabled, Duration callTimeout) {}

    /** @param retention 멱등 키 기록 보존 기간 */
    public record Idempotency(Duration retention) {}
}
