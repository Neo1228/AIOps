package aiops.target.toolruntime.config;

import aiops.target.toolruntime.mcp.client.McpClientProperties;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * tool-runtime 설정 ({@code aiops.target.tool-runtime.*}). 키 이름은 SSM 파라미터 {@code /aiops/target/tool-runtime/<key>}와 동일. SSM 연동 전까지
 * application.yml 값 사용.
 *
 * @param defaultToolTimeout 툴별 설정이 없는 툴의 실행 timeout
 * @param toolTimeouts 툴 이름별 실행 timeout. 밑줄 포함 이름은 대괄호 키 ({@code "[knowledge_search]"})
 * @param executionThreads 툴 실행 스레드 풀 크기 (플랫폼 스레드)
 * @param executionQueueCapacity 실행 대기열 상한. 스레드·대기열 모두 사용 중이면 제출 거절 ({@code 503 UPSTREAM_UNAVAILABLE})
 * @param idempotencyTtl 멱등 기록 보관 시간
 * @param idempotencyMaxEntries 멱등 기록 최대 항목 수
 * @param batchThreads 일괄 실행 동시 호출 수 (플랫폼 스레드)
 * @param mcpDiscoveryThreads 외부 MCP 서버 병렬 발견 스레드 수
 * @param mcpClients 외부 MCP 서버 목록. 비어 있으면 원격 툴 미등록
 * @param redisUri 멱등 기록 Redis URI. 실행 시 연결
 * @param evidenceBaseUrl 증거 manifest 조회 chat-api base URL
 * @param captureBaseUrl 증거 캡처 서비스 base URL
 * @param captureToken 증거 캡처 서비스 bearer token
 * @param prometheusBaseUrl Prometheus query base URL
 * @param intelligenceBaseUrl Incident Intelligence 조회 API base URL (읽기 전용, ADR-0069)
 * @param intelligenceToken 조회 API bearer token
 * @param grafanaPublicUrl 브라우저에서 열리는 Grafana base URL (Incident 근거 링크 생성)
 */
@ConfigurationProperties("aiops.target.tool-runtime")
public record ToolRuntimeProperties(
        Duration defaultToolTimeout,
        Map<String, Duration> toolTimeouts,
        int executionThreads,
        int executionQueueCapacity,
        Duration idempotencyTtl,
        int idempotencyMaxEntries,
        int batchThreads,
        int mcpDiscoveryThreads,
        List<McpClientProperties> mcpClients,
        String redisUri,
        String idempotencyPrefix,
        String evidenceBaseUrl,
        String captureBaseUrl,
        String captureToken,
        String prometheusBaseUrl,
        String intelligenceBaseUrl,
        String intelligenceToken,
        String grafanaPublicUrl) {

    public ToolRuntimeProperties {
        toolTimeouts = toolTimeouts == null ? Map.of() : Map.copyOf(toolTimeouts);
        mcpClients = mcpClients == null ? List.of() : List.copyOf(mcpClients);
        redisUri = redisUri == null || redisUri.isBlank() ? "redis://127.0.0.1:6379" : redisUri;
        idempotencyPrefix = idempotencyPrefix == null || idempotencyPrefix.isBlank()
                ? "aiops:tool-runtime:idempotency:"
                : idempotencyPrefix;
        evidenceBaseUrl =
                evidenceBaseUrl == null || evidenceBaseUrl.isBlank() ? "http://chat-api:8080" : evidenceBaseUrl;
        intelligenceBaseUrl = intelligenceBaseUrl == null || intelligenceBaseUrl.isBlank()
                ? "http://intelligence-api:8093"
                : intelligenceBaseUrl;
        intelligenceToken = intelligenceToken == null ? "" : intelligenceToken;
        grafanaPublicUrl =
                grafanaPublicUrl == null || grafanaPublicUrl.isBlank() ? "http://127.0.0.1:13000" : grafanaPublicUrl;
        if (executionQueueCapacity < 1) {
            throw new IllegalArgumentException("execution-queue-capacity must be at least 1");
        }
        if (batchThreads < 1) {
            throw new IllegalArgumentException("batch-threads must be at least 1");
        }
        if (mcpDiscoveryThreads < 1) {
            throw new IllegalArgumentException("mcp-discovery-threads must be at least 1");
        }
    }
}
