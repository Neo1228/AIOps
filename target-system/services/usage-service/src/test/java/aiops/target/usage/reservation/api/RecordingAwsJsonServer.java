package aiops.target.usage.reservation.api;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Queue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;

/**
 * 테스트 대역: AWS JSON 프로토콜(SQS) 응답 서버. 프로세스 내 JDK HTTP 서버, {@code X-Amz-Target}별 정해진 응답과 요청 기록.
 *
 * <p>응답 순서: {@link #enqueue}로 넣은 1회용 응답 우선, 소진 후 {@link #respond}의 기본 응답 (llm-gateway 테스트 대역 기반).
 */
final class RecordingAwsJsonServer implements AutoCloseable {

    static final StaticCredentialsProvider CREDENTIALS =
            StaticCredentialsProvider.create(AwsBasicCredentials.create("test", "test"));

    /** 요청 하나의 기록. */
    record Request(String target, String body) {}

    /** {@code X-Amz-Target} 하나의 응답. */
    record Response(int status, String body) {

        static Response ok(String body) {
            return new Response(200, body);
        }
    }

    private final HttpServer server;
    private final List<Request> requests = new CopyOnWriteArrayList<>();
    private final Map<String, Response> responses = new ConcurrentHashMap<>();
    private final Map<String, Queue<Response>> queued = new ConcurrentHashMap<>();
    private final Object arrivals = new Object();

    RecordingAwsJsonServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setExecutor(Executors.newCachedThreadPool());
        server.createContext("/", exchange -> {
            try (exchange) {
                String target = exchange.getRequestHeaders().getFirst("X-Amz-Target");
                requests.add(new Request(
                        target, new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8)));
                synchronized (arrivals) {
                    arrivals.notifyAll();
                }
                Response next = queued.getOrDefault(target, new ConcurrentLinkedQueue<>())
                        .poll();
                Response response = next != null
                        ? next
                        : responses.getOrDefault(
                                target, new Response(400, "{\"__type\":\"UnknownOperationException\"}"));
                byte[] bytes = response.body().getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().add("Content-Type", "application/x-amz-json-1.0");
                exchange.sendResponseHeaders(response.status(), bytes.length);
                exchange.getResponseBody().write(bytes);
            }
        });
        server.start();
    }

    URI endpoint() {
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
    }

    void respond(String target, Response response) {
        responses.put(target, response);
    }

    void enqueue(String target, Response response) {
        queued.computeIfAbsent(target, t -> new ConcurrentLinkedQueue<>()).add(response);
    }

    List<Request> requests(String target) {
        return requests.stream().filter(r -> target.equals(r.target())).toList();
    }

    /** 대상의 요청이 {@code count}개 도착할 때까지 대기. 도착 신호로 깨어나며, 제한 시간 안에 도착하지 않으면 false. */
    boolean awaitRequests(String target, int count, Duration timeout) throws InterruptedException {
        long deadline = System.nanoTime() + timeout.toNanos();
        synchronized (arrivals) {
            while (requests(target).size() < count) {
                long remaining = deadline - System.nanoTime();
                if (remaining <= 0) {
                    return false;
                }
                TimeUnit.NANOSECONDS.timedWait(arrivals, remaining);
            }
        }
        return true;
    }

    @Override
    public void close() {
        server.stop(0);
    }
}
