package aiops.target.chat.conversation.application;

import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.completed;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.completedWhen;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.problem;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.AgentRunRejectedException;
import aiops.target.chat.conversation.domain.AgentRunRequest;
import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationNotFoundException;
import aiops.target.chat.conversation.domain.DownstreamFailure;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageContent;
import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.chat.conversation.infrastructure.HttpAgentOrchestrator;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationAttachmentRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationSummaryRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryMessageRepository;
import aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.transaction.support.TransactionOperations;
import tools.jackson.databind.JsonNode;

/** 유스케이스 검증: 메모리 저장소 + 프로세스 내 HTTP 서버(agent-orchestrator 계약 응답) + 실제 HTTP 클라이언트. */
class ConversationServiceTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final Duration READ_TIMEOUT = Duration.ofMillis(500);

    private final RecordingAgentOrchestratorServer server = new RecordingAgentOrchestratorServer();
    private final InMemoryConversationRepository conversations = new InMemoryConversationRepository();
    private final InMemoryConversationSummaryRepository summaries = new InMemoryConversationSummaryRepository();
    private final InMemoryMessageRepository messages = new InMemoryMessageRepository();
    private final InMemoryConversationAttachmentRepository attachments = new InMemoryConversationAttachmentRepository();
    private final ConversationService service = new ConversationService(
            conversations,
            messages,
            summaries,
            attachments,
            java.util.Optional.empty(),
            new HttpAgentOrchestrator(server.baseUrl(), Duration.ofSeconds(1), READ_TIMEOUT),
            TransactionOperations.withoutTransaction(),
            Clock.fixed(NOW, ZoneOffset.UTC));

    private Conversation conversation;

    @BeforeEach
    void createConversation() {
        conversation = service.createConversation(new CreateConversationCommand(
                WorkspaceId.newId(), AgentId.newId(), Optional.of("t"), new IdempotencyKey("c-1")));
    }

    @AfterEach
    void stop() {
        server.close();
    }

    private MessageExchange send(String key, String content) {
        return service.sendMessage(
                new SendMessageCommand(conversation.id(), new MessageContent(content), new IdempotencyKey(key)));
    }

    private MessageExchange stored(String key) {
        return messages.findExchange(conversation.id(), new IdempotencyKey(key)).orElseThrow();
    }

    @Test
    void createConversationReplaysSameRequestAndRejectsDifferentBody() {
        CreateConversationCommand same = new CreateConversationCommand(
                conversation.workspaceId(), conversation.agentId(), Optional.of("t"), new IdempotencyKey("c-1"));
        CreateConversationCommand different = new CreateConversationCommand(
                conversation.workspaceId(), conversation.agentId(), Optional.of("x"), new IdempotencyKey("c-1"));

        assertThat(service.createConversation(same)).isEqualTo(conversation);
        assertThatThrownBy(() -> service.createConversation(different))
                .isInstanceOf(IdempotencyKeyReusedException.class);
    }

    @Test
    void completedRunMarksAssistantCompletedWithOutput() {
        server.respond(completed("hello back"));

        MessageExchange exchange = send("m-1", "hello");

        assertThat(exchange.userMessage().status()).isEqualTo(MessageStatus.ACCEPTED);
        assertThat(exchange.assistantMessage().status()).isEqualTo(MessageStatus.COMPLETED);
        assertThat(exchange.assistantMessage().content()).contains("hello back");
        assertThat(exchange.assistantMessage().runId()).isPresent();
        assertThat(stored("m-1").assistantMessage().status()).isEqualTo(MessageStatus.COMPLETED);
        JsonNode body = server.received().getFirst().body();
        assertThat(body.path("workspace_id").asString())
                .isEqualTo(conversation.workspaceId().toString());
        assertThat(body.path("agent_id").asString())
                .isEqualTo(conversation.agentId().toString());
        assertThat(body.path("message_id").asString())
                .isEqualTo(exchange.userMessage().id().toString());
        assertThat(server.received().getFirst().idempotencyKey())
                .isEqualTo(exchange.userMessage().id().toString());
    }

    @Test
    void laterMessageCarriesConversationContext() {
        server.respond(completed("a1"));
        send("m-1", "q1");

        send("m-2", "q2");

        JsonNode inputs = server.received().get(1).body().path("input_messages");
        assertThat(inputs.size()).isEqualTo(3);
        assertThat(inputs.get(0).path("content").asString()).isEqualTo("q1");
        assertThat(inputs.get(1).path("role").asString()).isEqualTo("ASSISTANT");
        assertThat(inputs.get(1).path("content").asString()).isEqualTo("a1");
        assertThat(inputs.get(2).path("content").asString()).isEqualTo("q2");
    }

    @Test
    void quotaRejectionIsPropagatedAndAssistantFails() {
        server.respond(problem(429, "QUOTA_EXCEEDED"));

        assertThatThrownBy(() -> send("m-1", "hello")).isInstanceOf(AgentRunRejectedException.class);

        Message assistant = stored("m-1").assistantMessage();
        assertThat(assistant.status()).isEqualTo(MessageStatus.FAILED);
        assertThat(assistant.error().orElseThrow().code()).isEqualTo(MessageErrorCode.QUOTA_EXCEEDED);
        assertThat(assistant.error().orElseThrow().httpStatus()).isEqualTo(429);
        assertThat(assistant.runId()).isPresent();
    }

    @Test
    void unknownAgentIsPropagatedAndAssistantFails() {
        server.respond(problem(404, "AGENT_NOT_FOUND"));

        assertThatThrownBy(() -> send("m-1", "hello")).isInstanceOf(AgentRunRejectedException.class);

        assertThat(stored("m-1").assistantMessage().error().orElseThrow().code())
                .isEqualTo(MessageErrorCode.AGENT_NOT_FOUND);
    }

    @Test
    void timeoutBecomesUpstreamTimeoutAndAssistantOutcomeUnknown() {
        // 게이트를 열지 않음: 응답 없이 read timeout 경로만 시험
        server.respond(completedWhen(new CountDownLatch(1)));

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(
                        AgentOrchestratorFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(DownstreamFailure.TIMED_OUT));

        Message assistant = stored("m-1").assistantMessage();
        assertThat(assistant.status()).isEqualTo(MessageStatus.OUTCOME_UNKNOWN);
        assertThat(assistant.error().orElseThrow().code()).isEqualTo(MessageErrorCode.UPSTREAM_TIMEOUT);
        assertThat(assistant.error().orElseThrow().message()).isEqualTo("upstream request timed out");
        assertThat(assistant.error().orElseThrow().httpStatus()).isEqualTo(504);
        assertThat(assistant.content()).isEmpty();
        assertThat(assistant.completedAt()).isPresent();
    }

    @Test
    void orchestratorGatewayTimeoutBecomesOutcomeUnknown() {
        server.respond(problem(504, "UPSTREAM_TIMEOUT"));

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(
                        AgentOrchestratorFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(DownstreamFailure.TIMED_OUT));

        Message assistant = stored("m-1").assistantMessage();
        assertThat(assistant.status()).isEqualTo(MessageStatus.OUTCOME_UNKNOWN);
        assertThat(assistant.error().orElseThrow().httpStatus()).isEqualTo(504);
    }

    @Test
    void unavailableOrchestratorStoresServiceUnavailableStatus() {
        server.respond(problem(503, "UPSTREAM_UNAVAILABLE"));

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(
                        AgentOrchestratorFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(DownstreamFailure.UNAVAILABLE));

        Message assistant = stored("m-1").assistantMessage();
        assertThat(assistant.status()).isEqualTo(MessageStatus.FAILED);
        assertThat(assistant.error().orElseThrow().code()).isEqualTo(MessageErrorCode.UPSTREAM_UNAVAILABLE);
        assertThat(assistant.error().orElseThrow().httpStatus()).isEqualTo(503);
    }

    @Test
    void sameKeyReplaysUnavailableFailureWithOriginalStatus() {
        server.respond(problem(503, "UPSTREAM_UNAVAILABLE"));
        assertThatThrownBy(() -> send("m-1", "hello")).isInstanceOf(AgentOrchestratorFailedException.class);

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(MessageExchangeFailedException.class, e -> {
                    assertThat(e.error().code()).isEqualTo(MessageErrorCode.UPSTREAM_UNAVAILABLE);
                    assertThat(e.error().httpStatus()).isEqualTo(503);
                });
        assertThat(server.received()).hasSize(1);
    }

    @Test
    void sameKeyReplaysOutcomeUnknownAsTimeoutFailure() {
        server.respond(problem(504, "UPSTREAM_TIMEOUT"));
        assertThatThrownBy(() -> send("m-1", "hello")).isInstanceOf(AgentOrchestratorFailedException.class);

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(MessageExchangeFailedException.class, e -> {
                    assertThat(e.error().code()).isEqualTo(MessageErrorCode.UPSTREAM_TIMEOUT);
                    assertThat(e.error().httpStatus()).isEqualTo(504);
                });
        assertThat(server.received()).hasSize(1);
    }

    @Test
    void serverErrorBecomesUpstreamUnavailableAndAssistantFails() {
        server.respond(problem(500, "INTERNAL_ERROR"));

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(
                        AgentOrchestratorFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(DownstreamFailure.ERROR_RESPONSE));

        assertThat(stored("m-1").assistantMessage().error().orElseThrow().code())
                .isEqualTo(MessageErrorCode.UPSTREAM_UNAVAILABLE);
        assertThat(stored("m-1").assistantMessage().error().orElseThrow().httpStatus())
                .isEqualTo(502);
    }

    @Test
    void sameKeyAndContentReplaysCompletedExchangeWithoutNewRun() {
        server.respond(completed("hello back"));
        MessageExchange first = send("m-1", "hello");

        MessageExchange replay = send("m-1", "hello");

        assertThat(replay.assistantMessage().id())
                .isEqualTo(first.assistantMessage().id());
        assertThat(replay.assistantMessage().content()).contains("hello back");
        assertThat(server.received()).hasSize(1);
        assertThat(messages.size()).isEqualTo(2);
    }

    @Test
    void sameKeyReplaysRecordedFailure() {
        server.respond(problem(429, "QUOTA_EXCEEDED"));
        assertThatThrownBy(() -> send("m-1", "hello")).isInstanceOf(AgentRunRejectedException.class);

        assertThatThrownBy(() -> send("m-1", "hello"))
                .isInstanceOfSatisfying(
                        MessageExchangeFailedException.class,
                        e -> assertThat(e.error().code()).isEqualTo(MessageErrorCode.QUOTA_EXCEEDED));
        assertThat(server.received()).hasSize(1);
    }

    @Test
    void sameKeyWithDifferentContentIsRejected() {
        server.respond(completed("hello back"));
        send("m-1", "hello");

        assertThatThrownBy(() -> send("m-1", "bye")).isInstanceOf(IdempotencyKeyReusedException.class);
    }

    @Test
    void sameKeyWhileFirstRequestRunsIsInProgress() throws InterruptedException {
        // 첫 요청은 테스트가 게이트를 열 때까지 하위 응답을 받지 못한 채 처리 중이다
        CountDownLatch release = new CountDownLatch(1);
        server.respond(completedWhen(release));
        CompletableFuture<MessageExchange> first = CompletableFuture.supplyAsync(() -> send("m-1", "hello"));
        assertThat(server.awaitReceived(1, Duration.ofSeconds(5))).isTrue();

        try {
            assertThatThrownBy(() -> send("m-1", "hello")).isInstanceOf(IdempotencyRequestInProgressException.class);
        } finally {
            release.countDown();
        }
        assertThat(first.join().assistantMessage().status()).isEqualTo(MessageStatus.COMPLETED);
    }

    @Test
    void unknownConversationIsRejectedWithoutRun() {
        assertThatThrownBy(() -> service.sendMessage(new SendMessageCommand(
                        ConversationId.newId(), new MessageContent("hello"), new IdempotencyKey("m-1"))))
                .isInstanceOf(ConversationNotFoundException.class);
        assertThat(server.received()).isEmpty();
    }

    @Test
    void inputMessagesTrimOldMessagesByCharacterBudget() {
        ConversationId id = conversation.id();
        List<Message> history = new java.util.ArrayList<>();
        for (int index = 0; index < 40; index++) {
            Message message =
                    Message.accept(MessageId.newId(), id, new MessageContent("m" + index + "x".repeat(2000)), NOW);
            history.add(message);
        }
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("final"), NOW);
        history.add(current);

        List<InputMessage> inputs = ConversationService.inputMessages(history, current);

        int chars = inputs.stream().mapToInt(input -> input.content().length()).sum();
        assertThat(chars).isLessThanOrEqualTo(AgentRunRequest.MAX_INPUT_CHARS);
        assertThat(inputs.getFirst().role()).isEqualTo(MessageRole.ASSISTANT);
        assertThat(inputs.getFirst().content()).startsWith("Earlier conversation summary");
        assertThat(inputs.getLast().content()).isEqualTo("final");
        assertThat(inputs).hasSizeLessThanOrEqualTo(AgentRunRequest.MAX_INPUT_MESSAGES);
    }

    @Test
    void reportsExtractiveSummaryFactRetention() {
        ConversationId id = conversation.id();
        List<Message> history = new java.util.ArrayList<>();
        for (int index = 0; index < 20; index++) {
            String fact = "FACT-" + String.format("%02d", index) + " ";
            history.add(Message.accept(MessageId.newId(), id, new MessageContent(fact + "x".repeat(2500)), NOW));
        }
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("final"), NOW);
        history.add(current);

        List<InputMessage> inputs = ConversationService.inputMessages(history, current);

        String summary = inputs.getFirst().content();
        long summaryFacts = java.util.stream.IntStream.range(0, 20)
                .filter(index -> summary.contains("FACT-" + String.format("%02d", index) + " "))
                .count();
        int retainedOld = inputs.size() - 2;
        int dropped = 20 - retainedOld;
        System.out.println("CONTEXT_SUMMARY_RETENTION=" + dropped + "/" + summaryFacts);

        assertThat(retainedOld).isGreaterThan(0);
        assertThat(summaryFacts).isGreaterThan(0);
        assertThat(inputs.getFirst().role()).isEqualTo(MessageRole.ASSISTANT);
    }

    @Test
    void reportsFactRetentionForFactsAtMessageEnd() {
        ConversationId id = conversation.id();
        List<Message> history = new java.util.ArrayList<>();
        for (int index = 0; index < 20; index++) {
            String fact = "FACT-" + String.format("%02d", index) + ".";
            String body = "x".repeat(1000) + ". " + "y".repeat(1400) + ". " + fact;
            history.add(Message.accept(MessageId.newId(), id, new MessageContent(body), NOW));
        }
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("final"), NOW);
        history.add(current);

        List<InputMessage> inputs = ConversationService.inputMessages(history, current);

        String summary = inputs.getFirst().content();
        long summaryFacts = java.util.stream.IntStream.range(0, 20)
                .filter(index -> summary.contains("FACT-" + String.format("%02d", index) + "."))
                .count();
        long prefixFacts = java.util.stream.IntStream.range(0, 20)
                .filter(index -> history.get(index)
                        .content()
                        .orElseThrow()
                        .substring(0, 160)
                        .contains("FACT-" + String.format("%02d", index) + "."))
                .count();
        int dropped = 20 - (inputs.size() - 2);
        System.out.println("CONTEXT_SUMMARY_FACT_END_RETENTION=" + dropped + "/" + summaryFacts + "/" + prefixFacts);

        assertThat(summaryFacts).isEqualTo(dropped);
        assertThat(prefixFacts).isZero();
    }

    @Test
    void storedSummaryReplacesCoveredMessages() {
        ConversationId id = conversation.id();
        Message first = Message.accept(MessageId.newId(), id, new MessageContent("old question"), NOW);
        Message second = Message.accept(MessageId.newId(), id, new MessageContent("new question"), NOW);
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("final"), NOW);
        summaries.save(new aiops.target.chat.conversation.domain.ConversationSummaryRecord(
                id, "Earlier conversation summary (extractive):\nUSER: old", first.id(), NOW));

        List<InputMessage> inputs =
                service.contextMessages(conversation.workspaceId(), id, List.of(first, second, current), current);

        assertThat(inputs.getFirst().role()).isEqualTo(MessageRole.ASSISTANT);
        assertThat(inputs.getFirst().content()).contains("old");
        assertThat(inputs)
                .extracting(InputMessage::content)
                .doesNotContain("old question")
                .contains("new question");
    }

    @Test
    void budgetOverflowPersistsSummaryThroughDroppedMessage() {
        ConversationId id = conversation.id();
        List<Message> history = new java.util.ArrayList<>();
        for (int index = 0; index < 20; index++) {
            String fact = "FACT-" + String.format("%02d", index) + " ";
            history.add(Message.accept(MessageId.newId(), id, new MessageContent(fact + "x".repeat(2500)), NOW));
        }
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("final"), NOW);
        history.add(current);

        List<InputMessage> inputs = service.contextMessages(conversation.workspaceId(), id, history, current);

        assertThat(inputs.getFirst().role()).isEqualTo(MessageRole.ASSISTANT);
        assertThat(summaries.find(id)).isPresent();
        assertThat(summaries.find(id).orElseThrow().content()).contains("FACT-00");
        assertThat(summaries.find(id).orElseThrow().throughMessageId()).isNotNull();
    }

    @Test
    void usesLlmSummaryWhenConfigured() {
        ConversationId id = conversation.id();
        List<Message> history = new java.util.ArrayList<>();
        for (int index = 0; index < 20; index++) {
            history.add(Message.accept(MessageId.newId(), id, new MessageContent("x".repeat(2500)), NOW));
        }
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("final"), NOW);
        history.add(current);
        ConversationService llm = new ConversationService(
                conversations,
                messages,
                summaries,
                attachments,
                java.util.Optional.of((workspaceId, dropped) ->
                        aiops.target.chat.conversation.domain.SummaryGeneration.llm("LLM summary", 1)),
                new HttpAgentOrchestrator(server.baseUrl(), Duration.ofSeconds(1), READ_TIMEOUT),
                TransactionOperations.withoutTransaction(),
                Clock.fixed(NOW, ZoneOffset.UTC));

        List<InputMessage> inputs = llm.contextMessages(conversation.workspaceId(), id, history, current);

        assertThat(inputs.getFirst().content()).contains("LLM summary");
        assertThat(summaries.find(id).orElseThrow().content()).contains("LLM summary");
        assertThat(summaries.find(id).orElseThrow().generator()).isEqualTo("llm");
        assertThat(summaries.find(id).orElseThrow().promptVersion()).isEqualTo(1);
    }

    @Test
    void inputMessagesStopAtCurrentUserMessageAndClipLongContent() {
        ConversationId id = conversation.id();
        Message earlier = Message.accept(MessageId.newId(), id, new MessageContent("q1"), NOW);
        Message longAnswer = Message.startResponse(MessageId.newId(), id, NOW);
        longAnswer.complete(AgentRunId.newId(), "a".repeat(9000), NOW);
        Message current = Message.accept(MessageId.newId(), id, new MessageContent("q2"), NOW);
        Message concurrentLater = Message.accept(MessageId.newId(), id, new MessageContent("q3"), NOW);

        List<InputMessage> inputs =
                ConversationService.inputMessages(List.of(earlier, longAnswer, current, concurrentLater), current);

        assertThat(inputs)
                .extracting(InputMessage::role)
                .containsExactly(MessageRole.USER, MessageRole.ASSISTANT, MessageRole.USER);
        assertThat(inputs.get(1).content()).hasSize(MessageContent.MAX_LENGTH);
        assertThat(inputs.getLast().content()).isEqualTo("q2");
    }

    @Test
    void includesAttachmentTextBeforeCurrentUserMessage() {
        attachments.add(new ConversationAttachment(
                AttachmentId.newId(), conversation.id(), "notes.txt", "text/plain", "alpha", NOW));
        Message current = Message.accept(MessageId.newId(), conversation.id(), new MessageContent("질문"), NOW);

        List<InputMessage> inputs =
                service.contextMessages(conversation.workspaceId(), conversation.id(), List.of(current), current);

        assertThat(inputs).extracting(InputMessage::content).contains("Attached file: notes.txt\nalpha");
        assertThat(inputs.getLast().content()).isEqualTo("질문");
    }
}
