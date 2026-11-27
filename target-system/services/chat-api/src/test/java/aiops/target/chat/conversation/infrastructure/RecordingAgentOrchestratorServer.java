package aiops.target.chat.conversation.infrastructure;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * agent-orchestrator 역할의 프로세스 내 HTTP 서버 (JDK {@code com.sun.net.httpserver}). 받은 요청 기록, 응답은 계약
 * (contracts/http/agent-orchestrator.openapi.yaml {@code createAgentRun}) 형태로 지정.
 */
public final class RecordingAgentOrchestratorServer implements AutoCloseable {

    /** 받은 요청: 헤더와 JSON 본문. */
    public record Received(String idempotencyKey, String baggage, JsonNode body) {}

    /** 보낼 응답. gate가 열린 뒤 전송 (테스트가 열거나 서버 종료 시 중단). */
    public record Reply(int status, String contentType, String body, CountDownLatch gate) {}

    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final CountDownLatch OPEN = new CountDownLatch(0);

    private final Object arrivals = new Object();

    private final List<Received> received = new CopyOnWriteArrayList<>();
    private final ExecutorService executor = Executors.newCachedThreadPool();
    private final HttpServer server;
    private volatile Function<Received, Reply> responder = completed("answer");

    public RecordingAgentOrchestratorServer() {
        try {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
        server.setExecutor(executor);
        server.createContext("/v1/agent-runs", exchange -> {
            try (exchange) {
                Received request = new Received(
                        exchange.getRequestHeaders().getFirst("Idempotency-Key"),
                        exchange.getRequestHeaders().getFirst("baggage"),
                        JSON.readTree(exchange.getRequestBody().readAllBytes()));
                received.add(request);
                synchronized (arrivals) {
                    arrivals.notifyAll();
                }
                Reply reply = responder.apply(request);
                reply.gate().await();
                byte[] body = reply.body().getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", reply.contentType());
                exchange.sendResponseHeaders(reply.status(), body.length == 0 ? -1 : body.length);
                exchange.getResponseBody().write(body);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (IOException e) {
                // 클라이언트 timeout 뒤 연결 종료: 응답 쓰기 실패 무시
            }
        });
        server.start();
    }

    public URI baseUrl() {
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
    }

    public List<Received> received() {
        return List.copyOf(received);
    }

    /** 요청이 {@code count}개 도착할 때까지 대기. 시간 경과가 아니라 도착 신호로 깨어난다. 제한 시간 안에 도착하지 않으면 false. */
    public boolean awaitReceived(int count, Duration timeout) throws InterruptedException {
        long deadline = System.nanoTime() + timeout.toNanos();
        synchronized (arrivals) {
            while (received.size() < count) {
                long remaining = deadline - System.nanoTime();
                if (remaining <= 0) {
                    return false;
                }
                TimeUnit.NANOSECONDS.timedWait(arrivals, remaining);
            }
        }
        return true;
    }

    public void respond(Function<Received, Reply> responder) {
        this.responder = responder;
    }

    /** 201 Run COMPLETED, output.content = content. 요청 식별자 그대로 반영. */
    public static Function<Received, Reply> completed(String content) {
        return request -> new Reply(201, "application/json", agentRun(request, "COMPLETED", content), OPEN);
    }

    /** 201 응답의 Run 상태 지정 (output 없음). */
    public static Function<Received, Reply> endedWithoutOutput(String status) {
        return request -> new Reply(201, "application/json", agentRun(request, status, null), OPEN);
    }

    /** Problem 응답. instance = 새 Run 경로. */
    public static Function<Received, Reply> problem(int status, String code) {
        String category = status < 500 ? "POLICY_REJECTION" : "SYSTEM_FAILURE";
        String body = """
                {"type": "about:blank", "title": "error", "status": %d, "detail": "failed",
                 "instance": "/v1/agent-runs/%s", "code": "%s", "category": "%s"}
                """.formatted(status, UUID.randomUUID(), code, category);
        return request -> new Reply(status, "application/problem+json", body, OPEN);
    }

    /** gate가 열린 뒤 201 COMPLETED. 열리지 않으면 응답하지 않는다 (클라이언트 timeout 시험). */
    public static Function<Received, Reply> completedWhen(CountDownLatch gate) {
        return request -> new Reply(201, "application/json", agentRun(request, "COMPLETED", "late answer"), gate);
    }

    private static String agentRun(Received request, String status, String content) {
        JsonNode body = request.body();
        String output = content == null ? "null" : JSON.writeValueAsString(java.util.Map.of("content", content));
        return """
                {"run_id": "%s", "workspace_id": "%s", "agent_id": "%s", "conversation_id": "%s",
                 "message_id": "%s", "status": "%s", "incomplete_reason": null, "error": null,
                 "reservation_id": "%s", "output": %s, "usage": {"input_tokens": 12, "output_tokens": 5},
                 "steps": [], "created_at": "2026-11-27T10:00:00Z", "completed_at": "2026-11-27T10:00:01Z"}
                """.formatted(
                        UUID.randomUUID(),
                        body.path("workspace_id").asString(),
                        body.path("agent_id").asString(),
                        body.path("conversation_id").asString(),
                        body.path("message_id").asString(),
                        status,
                        UUID.randomUUID(),
                        output);
    }

    /** 서버 종료. 응답 대기 중인 처리 스레드는 인터럽트로 함께 끝낸다. */
    @Override
    public void close() {
        server.stop(0);
        executor.shutdownNow();
    }
}
