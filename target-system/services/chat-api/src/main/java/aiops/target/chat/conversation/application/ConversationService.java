package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.AgentOrchestrator;
import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.AgentReply;
import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.AgentRunRejectedException;
import aiops.target.chat.conversation.domain.AgentRunRequest;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationAttachmentRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationNotFoundException;
import aiops.target.chat.conversation.domain.ConversationPage;
import aiops.target.chat.conversation.domain.ConversationPageToken;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.ConversationSummary;
import aiops.target.chat.conversation.domain.ConversationSummaryGenerator;
import aiops.target.chat.conversation.domain.ConversationSummaryRecord;
import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import aiops.target.chat.conversation.domain.DownstreamFailure;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageContent;
import aiops.target.chat.conversation.domain.MessageError;
import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessagePage;
import aiops.target.chat.conversation.domain.MessageRepository;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.chat.conversation.domain.SummaryGeneration;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.spi.LoggingEventBuilder;
import org.springframework.transaction.support.TransactionOperations;

/**
 * 대화 생성, 메시지 전송, 메시지 조회 유스케이스. 트랜잭션 경계와 멱등 처리 담당 (ADR-0009).
 *
 * <p>메시지 전송 순서: 트랜잭션 1(멱등 키 조회 → 사용자 메시지 ACCEPTED·어시스턴트 메시지 IN_PROGRESS 저장 → 맥락 조회) → Agent Run
 * 호출(트랜잭션 밖) → 트랜잭션 2(어시스턴트 메시지 COMPLETED·FAILED 조건부 전이). 저장 시각은 DB 정밀도(마이크로초)로 절삭.
 */
public class ConversationService {

    private static final Logger log = LoggerFactory.getLogger(ConversationService.class);

    static final String CREATE_CONVERSATION = "createConversation";
    static final String SEND_MESSAGE = "sendMessage";

    /** 하위 서비스 이름. 응답 대신 로그 {@code server.service.name}에만 기록. */
    static final String AGENT_ORCHESTRATOR = "agent-orchestrator";

    /** 같은 멱등 키 동시 생성 충돌 시 재판정 최대 횟수. */
    private static final int MAX_ATTEMPTS = 3;

    private final ConversationRepository conversations;
    private final MessageRepository messages;
    private final ConversationSummaryRepository summaries;
    private final ConversationAttachmentRepository attachments;
    private final Optional<ConversationSummaryGenerator> summaryGenerator;
    private final AgentOrchestrator orchestrator;
    private final TransactionOperations transactions;
    private final Clock clock;

    public ConversationService(
            ConversationRepository conversations,
            MessageRepository messages,
            ConversationSummaryRepository summaries,
            ConversationAttachmentRepository attachments,
            Optional<ConversationSummaryGenerator> summaryGenerator,
            AgentOrchestrator orchestrator,
            TransactionOperations transactions,
            Clock clock) {
        this.conversations = Objects.requireNonNull(conversations, "conversations must not be null");
        this.messages = Objects.requireNonNull(messages, "messages must not be null");
        this.summaries = Objects.requireNonNull(summaries, "summaries must not be null");
        this.attachments = Objects.requireNonNull(attachments, "attachments must not be null");
        this.summaryGenerator = Objects.requireNonNull(summaryGenerator, "summaryGenerator must not be null");
        this.orchestrator = Objects.requireNonNull(orchestrator, "orchestrator must not be null");
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    /**
     * 대화 생성. 같은 멱등 키·같은 본문 재요청은 기존 대화 반환.
     *
     * @throws IdempotencyKeyReusedException 같은 멱등 키, 다른 본문
     * @throws IdempotencyRequestInProgressException 같은 멱등 키 동시 요청의 결과가 재판정 횟수 안에 미확정
     */
    public Conversation createConversation(CreateConversationCommand command) {
        Objects.requireNonNull(command, "command must not be null");
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            Optional<Conversation> existing = conversations.findByIdempotencyKey(command.idempotencyKey());
            if (existing.isPresent()) {
                if (!existing.get().matchesRequest(command.workspaceId(), command.agentId(), command.title())) {
                    throw new IdempotencyKeyReusedException(command.idempotencyKey());
                }
                return existing.get();
            }
            Conversation conversation = new Conversation(
                    ConversationId.newId(),
                    command.workspaceId(),
                    command.agentId(),
                    command.title(),
                    command.idempotencyKey(),
                    now());
            if (conversations.add(conversation)) {
                logEvent(
                        "conversation_created",
                        "conversation_id",
                        conversation.id(),
                        "workspace_id",
                        conversation.workspaceId());
                return conversation;
            }
        }
        throw new IdempotencyRequestInProgressException(command.idempotencyKey());
    }

    /** 워크스페이스 대화 검색. 제목·메시지 본문 부분 일치, 생성 시각 내림차순. */
    public ConversationPage searchConversations(
            WorkspaceId workspaceId, String query, Optional<String> pageToken, int limit, boolean includeDeleted) {
        Optional<ConversationPageToken> cursor = pageToken.map(ConversationPageToken::decode);
        return conversations.search(workspaceId, query, cursor, limit, includeDeleted);
    }

    /** 대화 소프트 삭제. 부재·이미 삭제면 404. */
    public void deleteConversation(ConversationId conversationId) {
        if (!conversations.softDelete(conversationId)) {
            throw new ConversationNotFoundException(conversationId);
        }
    }

    /** 삭제된 대화 복구. 부재·삭제 상태 아님은 404. */
    public void restoreConversation(ConversationId conversationId) {
        if (!conversations.restore(conversationId)) {
            throw new ConversationNotFoundException(conversationId);
        }
    }

    /** 대화 조회. 부재 시 {@link ConversationNotFoundException}. */
    public Conversation getConversation(ConversationId id) {
        return conversations.findById(id).orElseThrow(() -> new ConversationNotFoundException(id));
    }

    /** 대화 메시지 페이지 (생성 시각 오름차순). */
    public MessagePage listMessages(ConversationId id, int pageSize, Optional<String> pageToken) {
        getConversation(id);
        return messages.listMessages(id, pageSize, pageToken);
    }

    /**
     * 메시지 전송: 사용자 메시지 저장, Agent Run 실행, 어시스턴트 메시지 종료 기록.
     *
     * <p>멱등 재요청: 같은 본문이면 COMPLETED 결과 반환, FAILED·OUTCOME_UNKNOWN 결과는 최초 응답 상태를 담은
     * {@link MessageExchangeFailedException}, 처리 중이면 {@link IdempotencyRequestInProgressException}. 다른 본문이면
     * {@link IdempotencyKeyReusedException}.
     *
     * @throws ConversationNotFoundException 대화 부재
     * @throws AgentRunRejectedException 하위 정책 거절 (어시스턴트 메시지 FAILED 저장 후)
     * @throws AgentOrchestratorFailedException 하위 시스템 장애 (어시스턴트 메시지 저장 후: 시간 초과는 OUTCOME_UNKNOWN, 그 밖은 FAILED)
     */
    public MessageExchange sendMessage(SendMessageCommand command) {
        Objects.requireNonNull(command, "command must not be null");
        Conversation conversation = getConversation(command.conversationId());
        StartedExchange started = startExchange(conversation, command);
        if (!started.created()) {
            return replay(started.exchange(), command);
        }
        return respond(conversation, started.exchange(), started.context());
    }

    private StartedExchange startExchange(Conversation conversation, SendMessageCommand command) {
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            StartedExchange started = transactions.execute(status -> tryStartExchange(conversation, command));
            if (started != null) {
                return started;
            }
        }
        throw new IdempotencyRequestInProgressException(command.idempotencyKey());
    }

    /** 트랜잭션 1. 같은 키의 동시 요청이 먼저 커밋했으면 null (쓰기 없음, 재조회로 판정). */
    private StartedExchange tryStartExchange(Conversation conversation, SendMessageCommand command) {
        Optional<MessageExchange> existing = messages.findExchange(conversation.id(), command.idempotencyKey());
        if (existing.isPresent()) {
            return new StartedExchange(existing.get(), List.of(), false);
        }
        Instant now = now();
        MessageExchange exchange = new MessageExchange(
                command.idempotencyKey(),
                Message.accept(MessageId.newId(), conversation.id(), command.content(), now),
                Message.startResponse(MessageId.newId(), conversation.id(), now));
        if (!messages.addExchange(exchange, SEND_MESSAGE)) {
            return null;
        }
        List<Message> context = messages.listConversationContext(conversation.id(), AgentRunRequest.MAX_INPUT_MESSAGES);
        return new StartedExchange(exchange, context, true);
    }

    private static MessageExchange replay(MessageExchange existing, SendMessageCommand command) {
        if (!existing.matchesRequest(command.content())) {
            throw new IdempotencyKeyReusedException(command.idempotencyKey());
        }
        Message assistant = existing.assistantMessage();
        return switch (assistant.status()) {
            case COMPLETED -> existing;
            case FAILED, OUTCOME_UNKNOWN ->
                throw new MessageExchangeFailedException(assistant.error().orElseThrow());
            case ACCEPTED, IN_PROGRESS -> throw new IdempotencyRequestInProgressException(command.idempotencyKey());
        };
    }

    private MessageExchange respond(Conversation conversation, MessageExchange exchange, List<Message> context) {
        Message user = exchange.userMessage();
        AgentRunRequest request = new AgentRunRequest(
                conversation.workspaceId(),
                conversation.agentId(),
                conversation.id(),
                user.id(),
                contextMessages(conversation.workspaceId(), conversation.id(), context, user));
        long startedAt = System.nanoTime();
        AgentReply reply;
        try {
            reply = orchestrator.createAgentRun(request);
        } catch (AgentRunRejectedException e) {
            MessageError error = MessageError.of(e.rejection().errorCode(), e.getMessage());
            failResponse(exchange, error, e.runId(), e, startedAt, MessageStatus.FAILED);
            throw e;
        } catch (AgentOrchestratorFailedException e) {
            DownstreamFailure failure = e.failure();
            MessageError error = new MessageError(failure.errorCode(), e.getMessage(), failure.httpStatus());
            failResponse(exchange, error, e.runId(), e, startedAt, failure.messageStatus());
            throw e;
        } catch (RuntimeException e) {
            MessageError error = MessageError.of(MessageErrorCode.INTERNAL_ERROR, "internal error");
            failResponse(exchange, error, Optional.empty(), e, startedAt, MessageStatus.FAILED);
            throw e;
        }
        Message assistant = exchange.assistantMessage();
        if (reply.error() != null) {
            assistant.fail(reply.error(), java.util.Optional.of(reply.runId()), now());
            saveResponse(assistant);
            logEvent(
                    "assistant_message_failed",
                    "conversation_id",
                    conversation.id(),
                    "message_id",
                    assistant.id(),
                    "run_id",
                    reply.runId(),
                    "server.service.name",
                    AGENT_ORCHESTRATOR,
                    "duration_ms",
                    elapsedMillis(startedAt));
            return exchange;
        }
        assistant.complete(reply.runId(), EvidenceMarkdown.normalize(reply.content()), now());
        saveResponse(assistant);
        logEvent(
                "assistant_message_completed",
                "conversation_id",
                conversation.id(),
                "message_id",
                assistant.id(),
                "run_id",
                reply.runId(),
                "server.service.name",
                AGENT_ORCHESTRATOR,
                "duration_ms",
                elapsedMillis(startedAt));
        return exchange;
    }

    /**
     * 어시스턴트 메시지 종료 저장: outcome이 OUTCOME_UNKNOWN이면(하위 시간 초과, Run이 계속 진행됐을 수 있음), 아니면 FAILED. 저장
     * 실패는 원래 예외에 suppressed로 첨부 (응답은 원래 오류 기준).
     */
    private void failResponse(
            MessageExchange exchange,
            MessageError error,
            Optional<AgentRunId> runId,
            RuntimeException failure,
            long startedAt,
            MessageStatus outcome) {
        Message assistant = exchange.assistantMessage();
        try {
            if (outcome == MessageStatus.OUTCOME_UNKNOWN) {
                assistant.markOutcomeUnknown(error, runId, now());
            } else {
                assistant.fail(error, runId, now());
            }
            saveResponse(assistant);
        } catch (RuntimeException saveFailure) {
            failure.addSuppressed(saveFailure);
            log.atError()
                    .setCause(saveFailure)
                    .addKeyValue("event", "assistant_message_failure_not_saved")
                    .addKeyValue("message_id", assistant.id())
                    .log("assistant_message_failure_not_saved message_id=" + assistant.id());
        }
        logEvent(
                outcome == MessageStatus.OUTCOME_UNKNOWN
                        ? "assistant_message_outcome_unknown"
                        : "assistant_message_failed",
                "conversation_id",
                assistant.conversationId(),
                "message_id",
                assistant.id(),
                "run_id",
                runId.map(AgentRunId::toString).orElse(null),
                "error_code",
                error.code(),
                "server.service.name",
                AGENT_ORCHESTRATOR,
                "detail",
                error.message(),
                "duration_ms",
                elapsedMillis(startedAt));
    }

    /** 트랜잭션 2: IN_PROGRESS → 종료 상태 조건부 전이. */
    private void saveResponse(Message assistant) {
        transactions.executeWithoutResult(status -> {
            if (!messages.update(assistant, MessageStatus.IN_PROGRESS, SEND_MESSAGE)) {
                throw new IllegalStateException("assistant message " + assistant.id() + " changed concurrently");
            }
        });
    }

    /**
     * 저장 요약을 재사용하는 맥락 조립. 저장된 {@code throughMessageId}까지는 요약으로 대체하고, 예산 초과분만 새로 요약한다.
     * 요약 저장 실패는 대화 응답을 막지 않는다.
     */
    List<InputMessage> contextMessages(
            WorkspaceId workspaceId, ConversationId conversationId, List<Message> context, Message user) {
        Optional<ConversationSummaryRecord> stored = summaries.find(conversationId);
        int start = 0;
        if (stored.isPresent()) {
            for (int index = 0; index < context.size(); index++) {
                if (context.get(index).id().equals(stored.get().throughMessageId())) {
                    start = index + 1;
                    break;
                }
            }
        }
        List<Message> history = new ArrayList<>();
        for (int index = start; index < context.size(); index++) {
            Message message = context.get(index);
            if (message.id().equals(user.id())) {
                break;
            }
            history.add(message);
        }
        List<InputMessage> inputs = new ArrayList<>();
        List<Message> mapped = new ArrayList<>();
        for (Message message : history) {
            message.content()
                    .filter(content -> !content.isEmpty())
                    .map(content -> content.substring(0, Math.min(content.length(), MessageContent.MAX_LENGTH)))
                    .ifPresent(content -> {
                        inputs.add(new InputMessage(message.role(), content));
                        mapped.add(message);
                    });
        }
        inputs.add(new InputMessage(MessageRole.USER, user.content().orElseThrow()));
        String attachmentText = ConversationAttachment.contextText(attachments.list(conversationId));
        int attachmentChars = attachmentText.isEmpty() ? 0 : attachmentText.length() + 32;
        int prefixChars = stored.map(record -> record.content().length()).orElse(0);
        int budget = AgentRunRequest.MAX_INPUT_CHARS - prefixChars - attachmentChars - 64;
        int from = 0;
        int chars = inputs.stream().mapToInt(input -> input.content().length()).sum();
        while (from < inputs.size() - 1 && chars > budget) {
            chars -= inputs.get(from).content().length();
            from++;
        }
        String summary = stored.map(ConversationSummaryRecord::content).orElse("");
        if (from > 0) {
            Message through = mapped.get(from - 1);
            SummaryGeneration addition = summaryGenerator.isPresent()
                    ? summarizeOrFallback(summaryGenerator.get(), workspaceId, inputs.subList(0, from))
                    : SummaryGeneration.extractive(ConversationSummary.of(inputs.subList(0, from)));
            summary = ConversationSummary.merge(summary, addition.content());
            ConversationSummaryRecord record = new ConversationSummaryRecord(
                    conversationId, summary, through.id(), now(), addition.generator(), addition.promptVersion());
            try {
                summaries.save(record);
            } catch (RuntimeException e) {
                log.warn("conversation summary save failed conversation={}", conversationId, e);
            }
        }
        List<InputMessage> result = new ArrayList<>();
        if (!summary.isEmpty()) {
            result.add(new InputMessage(MessageRole.ASSISTANT, summary));
        }
        result.addAll(inputs.subList(from, inputs.size()));
        int maxMessages =
                attachmentText.isEmpty() ? AgentRunRequest.MAX_INPUT_MESSAGES : AgentRunRequest.MAX_INPUT_MESSAGES - 1;
        while (result.size() > maxMessages) {
            result.remove(1);
        }
        if (!attachmentText.isEmpty()) {
            result.add(result.size() - 1, new InputMessage(MessageRole.USER, attachmentText));
        }
        return List.copyOf(result);
    }

    private static SummaryGeneration summarizeOrFallback(
            ConversationSummaryGenerator generator, WorkspaceId workspaceId, List<InputMessage> messages) {
        try {
            return generator.summarize(workspaceId, messages);
        } catch (RuntimeException e) {
            log.warn("llm conversation summary failed; falling back to extractive", e);
            return SummaryGeneration.extractive(ConversationSummary.of(messages));
        }
    }

    /**
     * Agent Run 입력 맥락: 이번 사용자 메시지 이전의 사용자·COMPLETED 어시스턴트 메시지 + 이번 사용자 메시지, 최근
     * {@value AgentRunRequest#MAX_INPUT_MESSAGES}건. 빈 내용 제외, 계약 상한(8000자) 초과 내용은 앞부분만 사용.
     */
    static List<InputMessage> inputMessages(List<Message> context, Message user) {
        List<InputMessage> inputs = new ArrayList<>();
        for (Message message : context) {
            if (message.id().equals(user.id())) {
                break;
            }
            message.content()
                    .filter(content -> !content.isEmpty())
                    .map(content -> content.substring(0, Math.min(content.length(), MessageContent.MAX_LENGTH)))
                    .ifPresent(content -> inputs.add(new InputMessage(message.role(), content)));
        }
        inputs.add(new InputMessage(MessageRole.USER, user.content().orElseThrow()));
        int from = Math.max(0, inputs.size() - AgentRunRequest.MAX_INPUT_MESSAGES);
        int chars = inputs.subList(from, inputs.size()).stream()
                .mapToInt(input -> input.content().length())
                .sum();
        int retainedBudget = AgentRunRequest.MAX_INPUT_CHARS - ConversationSummary.MAX_SUMMARY_CHARS - 64;
        while (from < inputs.size() - 1 && chars > retainedBudget) {
            chars -= inputs.get(from).content().length();
            from++;
        }
        if (from == 0) {
            return List.copyOf(inputs);
        }
        List<InputMessage> result = new ArrayList<>();
        result.add(new InputMessage(MessageRole.ASSISTANT, ConversationSummary.of(inputs.subList(0, from))));
        result.addAll(inputs.subList(from, inputs.size()));
        while (result.size() > AgentRunRequest.MAX_INPUT_MESSAGES) {
            result.remove(1);
        }
        return List.copyOf(result);
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.MICROS);
    }

    private static long elapsedMillis(long startedAt) {
        return Duration.ofNanos(System.nanoTime() - startedAt).toMillis();
    }

    /**
     * 사건 로그 (design-conventions §7.4 {@code event} 키). 키-값은 SLF4J key-value와 메시지 양쪽에 기록: JSON 구조화 출력 전환(P0-11)
     * 전까지 평문 로그에서도 조회 가능. 프롬프트·응답 본문 미기록.
     */
    private static void logEvent(String event, Object... keyValues) {
        LoggingEventBuilder builder = log.atInfo().addKeyValue("event", event);
        StringBuilder message = new StringBuilder(event);
        for (int i = 0; i + 1 < keyValues.length; i += 2) {
            String key = (String) keyValues[i];
            Object value = keyValues[i + 1];
            builder = builder.addKeyValue(key, value);
            message.append(' ').append(key).append('=').append(value);
        }
        builder.log(message.toString());
    }

    /** 트랜잭션 1 결과. created = false이면 같은 멱등 키의 기존 전송 (context 빈 목록). */
    private record StartedExchange(MessageExchange exchange, List<Message> context, boolean created) {}
}
