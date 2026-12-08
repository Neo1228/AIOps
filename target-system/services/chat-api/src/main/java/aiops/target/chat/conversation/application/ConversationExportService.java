package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationAttachmentRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageContent;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessagePage;
import aiops.target.chat.conversation.domain.MessageRepository;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.transaction.support.TransactionOperations;

/** 대화 JSON 내보내기·가져오기. 가져오기는 user/assistant 완료 쌍만 저장한다. */
public final class ConversationExportService {

    private static final int PAGE = 100;
    private final ConversationRepository conversations;
    private final MessageRepository messages;
    private final ConversationSummaryRepository summaries;
    private final ConversationAttachmentRepository attachments;
    private final TransactionOperations transactions;
    private final Clock clock;

    public ConversationExportService(
            ConversationRepository conversations,
            MessageRepository messages,
            ConversationSummaryRepository summaries,
            ConversationAttachmentRepository attachments,
            TransactionOperations transactions,
            Clock clock) {
        this.conversations = conversations;
        this.messages = messages;
        this.summaries = summaries;
        this.attachments = attachments;
        this.transactions = transactions;
        this.clock = clock;
    }

    public ConversationExportResponse export(ConversationId conversationId) {
        Conversation conversation = conversations
                .findById(conversationId)
                .orElseThrow(
                        () -> new aiops.target.chat.conversation.domain.ConversationNotFoundException(conversationId));
        List<Message> all = new ArrayList<>();
        Optional<String> token = Optional.empty();
        do {
            MessagePage page = messages.listMessages(conversationId, PAGE, token);
            all.addAll(page.items());
            token = page.nextPageToken();
        } while (token.isPresent());
        List<ConversationExportResponse.Message> exported = all.stream()
                .filter(message ->
                        message.status() == MessageStatus.ACCEPTED || message.status() == MessageStatus.COMPLETED)
                .map(message -> new ConversationExportResponse.Message(
                        message.id().value(),
                        message.role().name(),
                        message.status().name(),
                        message.content().orElse(""),
                        message.createdAt(),
                        message.completedAt().orElse(null)))
                .toList();
        ConversationExportResponse.Summary summary = summaries
                .find(conversationId)
                .map(record -> new ConversationExportResponse.Summary(
                        record.content(),
                        record.throughMessageId().value(),
                        record.updatedAt(),
                        record.generator(),
                        record.promptVersion()))
                .orElse(null);
        List<ConversationExportResponse.Attachment> exportedAttachments = attachments.list(conversationId).stream()
                .map(attachment -> new ConversationExportResponse.Attachment(
                        attachment.filename(), attachment.mediaType(), attachment.content(), attachment.createdAt()))
                .toList();
        return new ConversationExportResponse(
                ConversationExportResponse.FORMAT,
                now(),
                new ConversationExportResponse.Conversation(
                        conversation.workspaceId().value(),
                        conversation.agentId().value(),
                        conversation.title().orElse(null),
                        conversation.createdAt()),
                exported,
                exportedAttachments,
                summary);
    }

    public ConversationId importConversation(ConversationImportRequest request) {
        List<MessagePair> pairs = pairs(request);
        return transactions.execute(status -> {
            Conversation conversation = new Conversation(
                    ConversationId.newId(),
                    new WorkspaceId(request.workspaceId()),
                    new AgentId(request.agentId()),
                    Optional.ofNullable(request.title()),
                    new IdempotencyKey("import-" + UUID.randomUUID()),
                    now());
            if (!conversations.add(conversation)) {
                throw new IllegalStateException("conversation import conflict");
            }
            for (ConversationImportRequest.Attachment attachment : request.attachments() == null
                    ? List.<ConversationImportRequest.Attachment>of()
                    : request.attachments()) {
                if (!attachments.add(new ConversationAttachment(
                        AttachmentId.newId(),
                        conversation.id(),
                        attachment.filename(),
                        attachment.mediaType(),
                        attachment.content(),
                        now()))) {
                    throw new IllegalStateException("attachment import conflict");
                }
            }
            for (MessagePair pair : pairs) {
                Message user = Message.accept(MessageId.newId(), conversation.id(), pair.user(), now());
                Message assistant = Message.startResponse(MessageId.newId(), conversation.id(), now());
                assistant.complete(AgentRunId.newId(), pair.assistant(), now());
                MessageExchange exchange =
                        new MessageExchange(new IdempotencyKey("import-" + UUID.randomUUID()), user, assistant);
                if (!messages.addExchange(exchange, "importConversation")) {
                    throw new IllegalStateException("message import conflict");
                }
            }
            return conversation.id();
        });
    }

    private static List<MessagePair> pairs(ConversationImportRequest request) {
        List<MessagePair> pairs = new ArrayList<>();
        MessageContent pending = null;
        for (ConversationImportRequest.Message message : request.messages()) {
            if ("user".equalsIgnoreCase(message.role())) {
                if (pending != null) {
                    throw new IllegalArgumentException("user message must be followed by assistant message");
                }
                pending = new MessageContent(message.content());
            } else if ("assistant".equalsIgnoreCase(message.role())) {
                if (pending == null) {
                    throw new IllegalArgumentException("assistant message must follow user message");
                }
                pairs.add(new MessagePair(pending, message.content()));
                pending = null;
            } else {
                throw new IllegalArgumentException("unsupported import role: " + message.role());
            }
        }
        if (pending != null) {
            throw new IllegalArgumentException("user message must be followed by assistant message");
        }
        return pairs;
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.MICROS);
    }

    private record MessagePair(MessageContent user, String assistant) {}
}
