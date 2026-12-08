package aiops.target.chat.conversation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.chat.ChatDatabaseTest;
import aiops.target.chat.TestConversations;
import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.MessageContent;
import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.chat.conversation.infrastructure.HttpAgentOrchestrator;
import aiops.target.chat.conversation.infrastructure.JdbcConversationAttachmentRepository;
import aiops.target.chat.conversation.infrastructure.JdbcConversationRepository;
import aiops.target.chat.conversation.infrastructure.JdbcConversationSummaryRepository;
import aiops.target.chat.conversation.infrastructure.JdbcMessageRepository;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.support.TransactionOperations;

/** 유스케이스 + Compose PostgreSQL: 트랜잭션 경계, 조건부 전이, 같은 멱등 키 동시 전송. agent-orchestrator는 프로세스 내 HTTP 서버. */
@ChatDatabaseTest
class ConversationServiceDatabaseTests {

    private static final Duration READ_TIMEOUT = Duration.ofMillis(500);

    @Autowired
    JdbcConversationRepository conversationRepository;

    @Autowired
    JdbcMessageRepository messageRepository;

    @Autowired
    TransactionOperations transactions;

    @Autowired
    JdbcClient jdbcClient;

    private final AtomicInteger runs = new AtomicInteger();
    /** 하위 응답 게이트: 테스트가 열 때까지 응답하지 않는다. 시간 경과가 아니라 테스트 신호로 진행한다. */
    private volatile CountDownLatch hold = new CountDownLatch(0);
    /** 하위 호출이 도착했음을 알리는 신호. */
    private final CountDownLatch arrived = new CountDownLatch(1);

    private HttpServer server;
    private TestConversations conversations;
    private Conversation conversation;
    private ConversationService service;

    @BeforeEach
    void setUp() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setExecutor(Executors.newCachedThreadPool());
        server.createContext("/v1/agent-runs", exchange -> {
            try (exchange) {
                exchange.getRequestBody().readAllBytes();
                runs.incrementAndGet();
                arrived.countDown();
                hold.await();
                byte[] body = """
                        {"run_id": "%s", "status": "COMPLETED", "output": {"content": "answer"}}
                        """.formatted(UUID.randomUUID()).getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(201, body.length);
                exchange.getResponseBody().write(body);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (IOException e) {
                // 클라이언트 timeout 뒤 연결 종료
            }
        });
        server.start();
        conversations = new TestConversations(conversationRepository, jdbcClient);
        conversation = conversations.create(Instant.now());
        service = new ConversationService(
                conversationRepository,
                messageRepository,
                new JdbcConversationSummaryRepository(jdbcClient),
                new JdbcConversationAttachmentRepository(jdbcClient),
                java.util.Optional.empty(),
                new HttpAgentOrchestrator(
                        URI.create("http://127.0.0.1:" + server.getAddress().getPort()),
                        Duration.ofSeconds(1),
                        READ_TIMEOUT),
                transactions,
                Clock.systemUTC());
    }

    @AfterEach
    void tearDown() {
        hold.countDown();
        server.stop(0);
        conversations.deleteAll();
    }

    private MessageExchange send(String key) {
        return service.sendMessage(
                new SendMessageCommand(conversation.id(), new MessageContent("hello"), new IdempotencyKey(key)));
    }

    @Test
    void completedExchangeIsStoredWithTransitionHistory() {
        MessageExchange exchange = send("m-1");

        MessageExchange stored = messageRepository
                .findExchange(conversation.id(), new IdempotencyKey("m-1"))
                .orElseThrow();
        assertThat(stored.assistantMessage().status()).isEqualTo(MessageStatus.COMPLETED);
        assertThat(stored.assistantMessage().content()).contains("answer");
        assertThat(stored.assistantMessage().runId())
                .isEqualTo(exchange.assistantMessage().runId());
        assertThat(jdbcClient
                        .sql("SELECT count(*) FROM message_status_history WHERE message_id = :id")
                        .param("id", exchange.assistantMessage().id().value())
                        .query(Long.class)
                        .single())
                .isEqualTo(2);
    }

    @Test
    void timedOutExchangeIsStoredAsOutcomeUnknown() {
        hold = new CountDownLatch(1); // 응답하지 않음: read timeout 경로만 시험

        assertThatThrownBy(() -> send("m-1")).isInstanceOf(AgentOrchestratorFailedException.class);

        MessageExchange stored = messageRepository
                .findExchange(conversation.id(), new IdempotencyKey("m-1"))
                .orElseThrow();
        assertThat(stored.assistantMessage().status()).isEqualTo(MessageStatus.OUTCOME_UNKNOWN);
        assertThat(stored.assistantMessage().error().orElseThrow().code()).isEqualTo(MessageErrorCode.UPSTREAM_TIMEOUT);
    }

    @Test
    void concurrentSendsWithSameKeyStartOneRun() throws Exception {
        // 첫 실행이 하위 응답을 기다리는 동안 같은 키의 요청은 모두 진행 중 충돌이어야 한다 (게이트로 결정적 순서 고정)
        hold = new CountDownLatch(1);
        ExecutorService executor = Executors.newFixedThreadPool(8);
        try {
            Future<String> first = executor.submit(
                    () -> send("same").assistantMessage().status().name());
            assertThat(arrived.await(5, TimeUnit.SECONDS)).isTrue();

            List<Future<String>> conflicts = new ArrayList<>();
            for (int i = 0; i < 7; i++) {
                conflicts.add(executor.submit(() -> {
                    try {
                        return send("same").assistantMessage().status().name();
                    } catch (IdempotencyRequestInProgressException e) {
                        return "IN_PROGRESS_CONFLICT";
                    }
                }));
            }
            List<String> outcomes = new ArrayList<>();
            for (Future<String> conflict : conflicts) {
                outcomes.add(conflict.get(5, TimeUnit.SECONDS));
            }
            hold.countDown();
            outcomes.add(first.get(5, TimeUnit.SECONDS));
            assertThat(outcomes).hasSize(8).containsOnly("COMPLETED", "IN_PROGRESS_CONFLICT");
            assertThat(outcomes.stream().filter("COMPLETED"::equals).count()).isEqualTo(1);
        } finally {
            hold.countDown();
            executor.shutdownNow();
        }
        assertThat(runs).hasValue(1);
        assertThat(jdbcClient
                        .sql("SELECT count(*) FROM message WHERE conversation_id = :id")
                        .param("id", conversation.id().value())
                        .query(Long.class)
                        .single())
                .isEqualTo(2);
    }
}
