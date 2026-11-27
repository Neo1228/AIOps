package aiops.target.llmgateway.invocation.infrastructure;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;

/**
 * 테스트 대역: AWS JSON 프로토콜(SQS, SSM) 응답 서버. 프로세스 내 JDK HTTP 서버, {@code X-Amz-Target}별 정해진 응답과 요청 기록.
 */
final class RecordingAwsJsonServer implements AutoCloseable {

    static final StaticCredentialsProvider CREDENTIALS =
            StaticCredentialsProvider.create(AwsBasicCredentials.create("test", "test"));

    /** 요청 하나의 기록. */
    record Request(String target, String body) {}

    /**
     * {@code X-Amz-Target} 하나의 응답. gate가 열릴 때까지 보내지 않는다 (지연 응답 시험: 테스트가 열거나 서버 종료 시 중단).
     */
    record Response(int status, String body, CountDownLatch gate) {

        private static final CountDownLatch OPEN = new CountDownLatch(0);

        Response(int status, String body) {
            this(status, body, OPEN);
        }

        static Response ok(String body) {
            return new Response(200, body);
        }
    }

    private final HttpServer server;
    private final List<Request> requests = new CopyOnWriteArrayList<>();
    private final Map<String, Response> responses = new ConcurrentHashMap<>();

    RecordingAwsJsonServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setExecutor(Executors.newCachedThreadPool());
        server.createContext("/", exchange -> {
            try (exchange) {
                String target = exchange.getRequestHeaders().getFirst("X-Amz-Target");
                requests.add(new Request(
                        target, new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8)));
                Response response =
                        responses.getOrDefault(target, new Response(400, "{\"__type\":\"UnknownOperationException\"}"));
                byte[] bytes = response.body().getBytes(StandardCharsets.UTF_8);
                response.gate().await();
                exchange.getResponseHeaders().add("Content-Type", "application/x-amz-json-1.0");
                exchange.sendResponseHeaders(response.status(), bytes.length);
                exchange.getResponseBody().write(bytes);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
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

    List<Request> requests(String target) {
        return requests.stream().filter(r -> target.equals(r.target())).toList();
    }

    @Override
    public void close() {
        server.stop(0);
    }
}
