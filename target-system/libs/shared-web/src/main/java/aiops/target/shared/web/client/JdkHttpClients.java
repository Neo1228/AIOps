package aiops.target.shared.web.client;

import java.io.IOException;
import java.net.ConnectException;
import java.net.http.HttpClient;
import java.net.http.HttpConnectTimeoutException;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * 서비스 간 호출용 JDK {@link HttpClient}. HTTP/1.1, 리다이렉트 금지, 하위 서비스별 connect timeout은 호출 측이 정한다.
 *
 * <p>요청 전체 상한은 {@link #send}의 deadline이 맡는다. 상한 경과 시 교환을 취소해 본문 정체로 스레드가 무기한 묶이지 않게 한다.
 */
public final class JdkHttpClients {

    private JdkHttpClients() {}

    /** 하위 서비스 하나 전용 클라이언트 생성 (커넥션 풀 분리). */
    public static HttpClient create(Duration connectTimeout) {
        Objects.requireNonNull(connectTimeout, "connectTimeout must not be null");
        return HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(connectTimeout)
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
    }

    /**
     * 요청 전송과 응답 수신. 실패는 {@link OutboundFailure}로 분류한다.
     *
     * @param deadline 연결·헤더·본문 수신 전체 상한
     */
    public static HttpResponse<byte[]> send(HttpClient client, HttpRequest request, Duration deadline) {
        CompletableFuture<HttpResponse<byte[]>> exchange =
                client.sendAsync(request, HttpResponse.BodyHandlers.ofByteArray());
        try {
            return exchange.get(deadline.toNanos(), TimeUnit.NANOSECONDS);
        } catch (TimeoutException e) {
            exchange.cancel(true);
            throw new OutboundFailure(OutboundFailure.Kind.TIMED_OUT, "upstream request timed out", e);
        } catch (InterruptedException e) {
            exchange.cancel(true);
            Thread.currentThread().interrupt();
            throw new OutboundFailure(OutboundFailure.Kind.INTERRUPTED, "upstream request interrupted", e);
        } catch (ExecutionException e) {
            throw classify(e.getCause() == null ? e : e.getCause());
        }
    }

    private static OutboundFailure classify(Throwable cause) {
        return switch (cause) {
            case HttpConnectTimeoutException e ->
                new OutboundFailure(OutboundFailure.Kind.CONNECT_TIMED_OUT, "upstream connection timed out", e);
            case HttpTimeoutException e ->
                new OutboundFailure(OutboundFailure.Kind.TIMED_OUT, "upstream request timed out", e);
            case ConnectException e ->
                new OutboundFailure(OutboundFailure.Kind.CONNECTION_FAILED, "upstream connection failed", e);
            case IOException e ->
                new OutboundFailure(OutboundFailure.Kind.NO_RESPONSE, "upstream connection closed without response", e);
            default -> new OutboundFailure(OutboundFailure.Kind.OTHER, "upstream request failed", cause);
        };
    }
}
