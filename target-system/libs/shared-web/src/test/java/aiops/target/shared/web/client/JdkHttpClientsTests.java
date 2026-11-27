package aiops.target.shared.web.client;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class JdkHttpClientsTests {

    private final CountDownLatch release = new CountDownLatch(1);
    private HttpServer server;

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.start();
    }

    @AfterEach
    void stopServer() {
        release.countDown();
        server.stop(0);
    }

    @Test
    void returnsResponseFromReachableServer() {
        server.createContext("/ok", exchange -> reply(exchange, 200, "ready"));

        HttpResponse<byte[]> response =
                JdkHttpClients.send(JdkHttpClients.create(Duration.ofSeconds(2)), get("/ok"), Duration.ofSeconds(5));

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(new String(response.body())).isEqualTo("ready");
    }

    @Test
    void classifiesExceededDeadlineAsTimedOutAndKeepsServerResponseOut() {
        // 서버는 테스트가 풀어줄 때까지 응답하지 않는다. 시간 경과는 deadline 타이머로만 발생한다.
        server.createContext("/held", exchange -> {
            await(release);
            reply(exchange, 200, "late");
        });

        assertThatThrownBy(() -> JdkHttpClients.send(
                        JdkHttpClients.create(Duration.ofSeconds(2)), get("/held"), Duration.ofMillis(100)))
                .isInstanceOfSatisfying(
                        OutboundFailure.class, e -> assertThat(e.kind()).isEqualTo(OutboundFailure.Kind.TIMED_OUT));
    }

    @Test
    void classifiesRefusedConnectionAsConnectionFailed() throws IOException {
        int closedPort;
        try (ServerSocket probe = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
            closedPort = probe.getLocalPort();
        }
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + closedPort + "/refused"))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();

        assertThatThrownBy(() -> JdkHttpClients.send(
                        JdkHttpClients.create(Duration.ofSeconds(2)), request, Duration.ofSeconds(5)))
                .isInstanceOfSatisfying(
                        OutboundFailure.class,
                        e -> assertThat(e.kind()).isEqualTo(OutboundFailure.Kind.CONNECTION_FAILED));
    }

    @Test
    void createsClientThatDoesNotFollowRedirects() {
        server.createContext("/moved", exchange -> {
            exchange.getResponseHeaders().add("Location", "/ok");
            exchange.sendResponseHeaders(302, -1);
            exchange.close();
        });

        HttpResponse<byte[]> response =
                JdkHttpClients.send(JdkHttpClients.create(Duration.ofSeconds(2)), get("/moved"), Duration.ofSeconds(5));

        assertThat(response.statusCode()).isEqualTo(302);
        assertThat(JdkHttpClients.create(Duration.ofSeconds(2)).version()).isEqualTo(HttpClient.Version.HTTP_1_1);
    }

    private HttpRequest get(String path) {
        return HttpRequest.newBuilder(
                        URI.create("http://127.0.0.1:" + server.getAddress().getPort() + path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
    }

    private static void reply(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes();
        exchange.sendResponseHeaders(status, bytes.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(bytes);
        }
    }

    private static void await(CountDownLatch latch) {
        try {
            latch.await();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
