package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.shared.web.HeaderNames;
import aiops.target.shared.web.client.JdkHttpClients;
import aiops.target.shared.web.client.OutboundFailure;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Map;
import java.util.Objects;
import java.util.function.Supplier;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

/**
 * 하위 서비스 하나의 JSON HTTP 호출. 하위 서비스마다 별도 인스턴스 (JDK {@link HttpClient} 커넥션 풀·실행 스레드 분리, 격벽).
 *
 * <ul>
 *   <li>timeout: connect timeout은 클라이언트, 요청 전체(연결·헤더·본문 수신) 상한은 read timeout과 호출 측 남은 시간 중 작은 값
 *   <li>재시도 없음
 *   <li>응답 분류: 2xx 본문 해석, 4xx ProblemDetail {@code code} 있으면 정책 거절, 504 timeout, 그 밖 오류 응답
 *   <li>전파 헤더: {@code traceparent}(수신 값), {@code baggage: workspace_id=…}
 * </ul>
 */
final class DownstreamHttpClient {

    private final Downstream downstream;
    private final String baseUrl;
    private final Supplier<Duration> readTimeout;
    private final HttpClient httpClient;
    private final JsonMapper jsonMapper;

    DownstreamHttpClient(Downstream downstream, URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this(downstream, baseUrl, connectTimeout, () -> readTimeout);
    }

    DownstreamHttpClient(Downstream downstream, URI baseUrl, Duration connectTimeout, Supplier<Duration> readTimeout) {
        this.downstream = Objects.requireNonNull(downstream, "downstream must not be null");
        this.baseUrl = Objects.requireNonNull(baseUrl, "baseUrl must not be null")
                .toString()
                .replaceAll("/+$", "");
        requirePositive(connectTimeout, "connectTimeout");
        Objects.requireNonNull(readTimeout, "readTimeout must not be null");
        this.readTimeout = readTimeout;
        this.httpClient = JdkHttpClients.create(connectTimeout);
        this.jsonMapper = JsonMapper.builder()
                .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .build();
    }

    Downstream downstream() {
        return downstream;
    }

    /** 적용 중인 read timeout. */
    Duration readTimeout() {
        return requirePositive(readTimeout.get(), "readTimeout");
    }

    JsonMapper jsonMapper() {
        return jsonMapper;
    }

    /**
     * JSON POST. body가 null이면 본문 없음.
     *
     * @param timeout 호출 측 남은 시간. read timeout보다 크면 read timeout 적용, 0 이하면 전송 없이 TIMED_OUT
     */
    <T> T post(
            String path,
            Object body,
            Map<String, String> headers,
            PropagationContext context,
            Duration timeout,
            Class<T> responseType) {
        HttpRequest.BodyPublisher publisher = body == null
                ? HttpRequest.BodyPublishers.noBody()
                : HttpRequest.BodyPublishers.ofByteArray(jsonMapper.writeValueAsBytes(body));
        HttpRequest.Builder request =
                request(path, headers, context, effective(timeout)).POST(publisher);
        if (body != null) {
            request.header("Content-Type", "application/json");
        }
        return exchange(request.build(), effective(timeout), responseType);
    }

    <T> T get(String path, PropagationContext context, Duration timeout, Class<T> responseType) {
        Duration effective = effective(timeout);
        return exchange(request(path, Map.of(), context, effective).GET().build(), effective, responseType);
    }

    private HttpRequest.Builder request(
            String path, Map<String, String> headers, PropagationContext context, Duration timeout) {
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(baseUrl + path))
                .timeout(timeout)
                .header("Accept", "application/json")
                .header(HeaderNames.BAGGAGE, "workspace_id=" + context.workspaceId());
        context.traceparent().ifPresent(value -> request.header(HeaderNames.TRACEPARENT, value));
        headers.forEach(request::header);
        return request;
    }

    private Duration effective(Duration timeout) {
        Objects.requireNonNull(timeout, "timeout must not be null");
        if (timeout.isNegative() || timeout.isZero()) {
            throw new DownstreamFailedException(downstream, DownstreamFailure.TIMED_OUT, "agent run deadline exceeded");
        }
        Duration limit = readTimeout();
        return timeout.compareTo(limit) < 0 ? timeout : limit;
    }

    private <T> T exchange(HttpRequest request, Duration timeout, Class<T> responseType) {
        HttpResponse<byte[]> response = send(request, timeout);
        int status = response.statusCode();
        if (status >= 200 && status < 300) {
            try {
                T value = jsonMapper.readValue(response.body(), responseType);
                if (value == null) {
                    throw failure(DownstreamFailure.ERROR_RESPONSE, "upstream returned empty response body", null);
                }
                return value;
            } catch (JacksonException e) {
                throw failure(DownstreamFailure.ERROR_RESPONSE, "upstream returned unreadable response body", e);
            }
        }
        if (status >= 400 && status < 500) {
            ProblemBody problem = problem(response.body());
            if (problem != null && problem.code() != null && !problem.code().isBlank()) {
                String detail = problem.detail() == null ? "upstream rejected the request" : problem.detail();
                throw new DownstreamRejectedException(downstream, problem.code(), status, detail);
            }
        }
        DownstreamFailure failure = status == 504 ? DownstreamFailure.TIMED_OUT : DownstreamFailure.ERROR_RESPONSE;
        throw failure(failure, "upstream responded with status " + status, null);
    }

    /** 요청 전체 상한 경과 시 교환 취소 후 TIMED_OUT. 헤더 이후 본문 정체의 무기한 스레드 점유 방지. */
    private HttpResponse<byte[]> send(HttpRequest request, Duration timeout) {
        try {
            return JdkHttpClients.send(httpClient, request, timeout);
        } catch (OutboundFailure e) {
            throw failureOf(e);
        }
    }

    private DownstreamFailedException failureOf(OutboundFailure e) {
        DownstreamFailure failure = switch (e.kind()) {
            case CONNECT_TIMED_OUT, CONNECTION_FAILED -> DownstreamFailure.CONNECTION_FAILED;
            case TIMED_OUT -> DownstreamFailure.TIMED_OUT;
            case NO_RESPONSE, INTERRUPTED -> DownstreamFailure.NO_RESPONSE;
            case OTHER -> DownstreamFailure.ERROR_RESPONSE;
        };
        return failure(failure, e.getMessage(), e);
    }

    private DownstreamFailedException failure(DownstreamFailure failure, String symptom, Throwable cause) {
        return new DownstreamFailedException(downstream, failure, symptom, cause);
    }

    private ProblemBody problem(byte[] body) {
        try {
            return jsonMapper.readValue(body, ProblemBody.class);
        } catch (JacksonException e) {
            return null;
        }
    }

    private static Duration requirePositive(Duration value, String name) {
        Objects.requireNonNull(value, name + " must not be null");
        if (value.isNegative() || value.isZero()) {
            throw new IllegalArgumentException(name + " must be positive");
        }
        return value;
    }

    /** 하위 서비스 오류 응답(RFC 9457 Problem) 중 판정에 쓰는 멤버. */
    record ProblemBody(
            @JsonProperty("code") String code,
            @JsonProperty("detail") String detail) {}
}
