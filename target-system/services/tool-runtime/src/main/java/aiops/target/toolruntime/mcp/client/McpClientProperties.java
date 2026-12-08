package aiops.target.toolruntime.mcp.client;

import java.net.URI;
import java.time.Duration;
import java.util.Objects;

/**
 * 외부 MCP 서버 연결 설정 ({@code aiops.target.tool-runtime.mcp-clients[]}).
 *
 * @param name 서버 이름. 툴 이름 접두사 기본값에 사용
 * @param url Streamable HTTP 엔드포인트
 * @param toolPrefix 로컬 툴 이름 접두사. 미지정 시 {@code mcp_<name>_}
 * @param timeout initialize·list·call 요청 timeout
 * @param required true면 연결·목록 실패 시 기동 실패
 */
public record McpClientProperties(String name, URI url, String toolPrefix, Duration timeout, boolean required) {

    public McpClientProperties {
        Objects.requireNonNull(name, "name must not be null");
        Objects.requireNonNull(url, "url must not be null");
        if (name.isBlank()) {
            throw new IllegalArgumentException("mcp client name must not be blank");
        }
        timeout = timeout == null ? Duration.ofSeconds(5) : timeout;
        if (timeout.isNegative() || timeout.isZero()) {
            throw new IllegalArgumentException("mcp client timeout must be positive");
        }
        toolPrefix = toolPrefix == null || toolPrefix.isBlank() ? "mcp_" + name + "_" : toolPrefix;
    }
}
