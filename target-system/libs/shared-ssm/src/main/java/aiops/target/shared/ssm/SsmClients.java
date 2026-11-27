package aiops.target.shared.ssm;

import java.net.URI;
import java.time.Duration;
import java.util.Objects;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.SsmClientBuilder;

/** SSM 클라이언트 생성. 연결·호출 시간 상한을 명시하고 커넥션 풀은 조회용으로 작게 둔다 (ADR-0002). */
public final class SsmClients {

    private static final int MAX_CONNECTIONS = 2;

    private SsmClients() {}

    /**
     * @param endpointUrl 비어 있으면 AWS 기본 엔드포인트, 값이 있으면 로컬 에뮬레이터 등 재정의
     * @param callTimeout 소켓 읽기와 API 호출 전체 상한
     */
    public static SsmClient create(String region, String endpointUrl, Duration connectTimeout, Duration callTimeout) {
        Objects.requireNonNull(connectTimeout, "connectTimeout must not be null");
        Objects.requireNonNull(callTimeout, "callTimeout must not be null");
        SsmClientBuilder builder = SsmClient.builder()
                .region(Region.of(region))
                .httpClientBuilder(Apache5HttpClient.builder()
                        .maxConnections(MAX_CONNECTIONS)
                        .connectionTimeout(connectTimeout)
                        .socketTimeout(callTimeout))
                .overrideConfiguration(c -> c.apiCallTimeout(callTimeout));
        if (endpointUrl != null && !endpointUrl.isBlank()) {
            builder.endpointOverride(URI.create(endpointUrl));
        }
        return builder.build();
    }
}
