package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.shared.web.StandardHeaders;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpConnectTimeoutException;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

/**
 * 하위 서비스 하나의 JSON HTTP 호출. 하위 서비스마다 별도 인스턴스 (JDK {@link HttpClient} 커넥션 풀·실행 스레드 분리, 격벽).
 *
 * <ul>
 *   <li>timeout: connect timeout은 클라이언트, 요청 전체(연결·헤더·본문 수신) 상한은 read timeout과 호출 측 남은 시간 중 작은 값
 *   <li>재시도 없음
 *   <li>응답 분류: 2xx 본문 해석, 4xx Problem {@code code} 있으면 정책 거절, 504 timeout, 그 밖 오류 응답
 *   <li>전파 헤더: {@code traceparent}(수신 값), {@code baggage: workspace_id=…}
 * </ul>
 */
final class DownstreamHttpClient {

    private final Downstream downstream;
    private final String baseUrl;
    private final Duration readTimeout;
    private final HttpClient httpClient;
    private final JsonMapper jsonMapper;

    DownstreamHttpClient(Downstream downstream, URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this.downstream = Objects.requireNonNull(downstream, "downstream must not be null");
        this.baseUrl = Objects.requireNonNull(baseUrl, "baseUrl must not be null")
                .toString()
                .replaceAll("/+$", "");
        requirePositive(connectTimeout, "connectTimeout");
        this.readTimeout = requirePositive(readTimeout, "readTimeout");
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(connectTimeout)
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
        this.jsonMapper = JsonMapper.builder()
                .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .build();
    }

    Downstream downstream() {
        return downstream;
    }

    /** 적용 중인 read timeout. */
    Duration readTimeout() {
        return readTimeout;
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
                .header(StandardHeaders.BAGGAGE, "workspace_id=" + context.workspaceId());
        context.traceparent().ifPresent(value -> request.header(StandardHeaders.TRACEPARENT, value));
        headers.forEach(request::header);
        return request;
    }

    private Duration effective(Duration timeout) {
        Objects.requireNonNull(timeout, "timeout must not be null");
        if (timeout.isNegative() || timeout.isZero()) {
            throw new DownstreamFailedException(downstream, DownstreamFailure.TIMED_OUT, "agent run deadline exceeded");
        }
        return timeout.compareTo(readTimeout) < 0 ? timeout : readTimeout;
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
        CompletableFuture<HttpResponse<byte[]>> exchange =
                httpClient.sendAsync(request, HttpResponse.BodyHandlers.ofByteArray());
        try {
            return exchange.get(timeout.toNanos(), TimeUnit.NANOSECONDS);
        } catch (TimeoutException e) {
            exchange.cancel(true);
            throw failure(DownstreamFailure.TIMED_OUT, "upstream request timed out", e);
        } catch (InterruptedException e) {
            exchange.cancel(true);
            Thread.currentThread().interrupt();
            throw failure(DownstreamFailure.NO_RESPONSE, "upstream request interrupted", e);
        } catch (ExecutionException e) {
            throw failureOf(e.getCause() == null ? e : e.getCause());
        }
    }

    private DownstreamFailedException failureOf(Throwable cause) {
        return switch (cause) {
            case HttpConnectTimeoutException e ->
                failure(DownstreamFailure.CONNECTION_FAILED, "upstream connection timed out", e);
            case HttpTimeoutException e -> failure(DownstreamFailure.TIMED_OUT, "upstream request timed out", e);
            case ConnectException e -> failure(DownstreamFailure.CONNECTION_FAILED, "upstream connection failed", e);
            case IOException e ->
                failure(DownstreamFailure.NO_RESPONSE, "upstream connection closed without response", e);
            default -> failure(DownstreamFailure.ERROR_RESPONSE, "upstream request failed", cause);
        };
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
