package aiops.target.toolruntime.incident.infrastructure;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import tools.jackson.databind.ObjectMapper;

/** Incident Intelligence 조회 API 클라이언트. GET 전용, 연결 0.8초·응답 2.5초 상한. */
public final class IntelligenceApiClient {

    /** 응답 상태와 JSON 본문. 본문이 JSON 객체가 아니면 빈 맵. */
    public record Response(int status, Map<String, Object> body) {}

    private final URI baseUrl;
    private final String token;
    private final ObjectMapper objectMapper;
    private final HttpClient client =
            HttpClient.newBuilder().connectTimeout(Duration.ofMillis(800)).build();

    public IntelligenceApiClient(URI baseUrl, String token, ObjectMapper objectMapper) {
        this.baseUrl = baseUrl;
        this.token = token == null ? "" : token;
        this.objectMapper = objectMapper;
    }

    /** 쿼리 값은 URL 인코딩. 같은 이름 반복 지정 가능. 전송·파싱 실패는 예외. */
    public Response get(String path, Map<String, List<String>> query) throws IOException, InterruptedException {
        StringBuilder target = new StringBuilder(path);
        char separator = '?';
        for (Map.Entry<String, List<String>> entry : query.entrySet()) {
            for (String value : entry.getValue()) {
                target.append(separator)
                        .append(URLEncoder.encode(entry.getKey(), StandardCharsets.UTF_8))
                        .append('=')
                        .append(URLEncoder.encode(value, StandardCharsets.UTF_8));
                separator = '&';
            }
        }
        HttpRequest.Builder request = HttpRequest.newBuilder(baseUrl.resolve(target.toString()))
                .timeout(Duration.ofMillis(2500))
                .GET();
        if (!token.isBlank()) request.header("Authorization", "Bearer " + token);
        HttpResponse<String> response = client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        Map<String, Object> body = Map.of();
        if (response.statusCode() == 200) {
            @SuppressWarnings("unchecked")
            Map<String, Object> parsed = objectMapper.readValue(response.body(), Map.class);
            body = parsed;
        } else if (!response.body().isBlank()) {
            try {
                @SuppressWarnings("unchecked")
                Map<String, Object> parsed = objectMapper.readValue(response.body(), Map.class);
                body = parsed;
            } catch (RuntimeException notJson) {
                body = Map.of();
            }
        }
        return new Response(response.statusCode(), body);
    }
}
