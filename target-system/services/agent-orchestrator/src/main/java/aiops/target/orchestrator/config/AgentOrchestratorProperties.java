package aiops.target.orchestrator.config;

import java.net.URI;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * agent-orchestrator 설정 ({@code aiops.target.*}). 시간 키는 SSM 파라미터 {@code /aiops/target/agent-orchestrator/<key>}와 대응 (대체값).
 *
 * @param agentRun Run 실행 설정
 * @param downstream 하위 서비스 호출 설정
 * @param aws AWS SDK 클라이언트 공통 설정 (Floci 엔드포인트)
 * @param parameterStore SSM Parameter Store 조회 설정
 */
@ConfigurationProperties("aiops.target")
public record AgentOrchestratorProperties(
        Run agentRun, DownstreamServices downstream, Aws aws, ParameterStore parameterStore) {

    /** @param timeout Run 전체 제한 시간 대체값 ({@code agent-run-timeout}) */
    public record Run(Duration timeout) {}

    /**
     * @param usageService usage-service 호출
     * @param llmGateway llm-gateway 호출
     * @param toolRuntime tool-runtime 호출
     */
    public record DownstreamServices(Service usageService, Service llmGateway, Service toolRuntime) {}

    /**
     * @param baseUrl base URL
     * @param connectTimeout 연결 timeout
     * @param readTimeout 요청 전체 상한 대체값 ({@code <service>-read-timeout})
     */
    public record Service(URI baseUrl, Duration connectTimeout, Duration readTimeout) {}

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
}
