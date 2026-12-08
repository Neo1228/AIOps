package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.ConversationFork;
import aiops.target.chat.conversation.domain.ConversationForkRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationSummaryRecord;
import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessagePage;
import aiops.target.chat.conversation.domain.MessageRepository;
import java.time.Clock;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/** 대화 분기: 원본의 완료 메시지 쌍을 지정 메시지까지 복제하고 계보·요약을 연결한다. */
public final class ConversationForkService {

    private final ConversationExportService exportService;
    private final MessageRepository messages;
    private final ConversationSummaryRepository summaries;
    private final ConversationForkRepository forks;
    private final Clock clock;

    public ConversationForkService(
            ConversationExportService exportService,
            MessageRepository messages,
            ConversationSummaryRepository summaries,
            ConversationForkRepository forks,
            Clock clock) {
        this.exportService = exportService;
        this.messages = messages;
        this.summaries = summaries;
        this.forks = forks;
        this.clock = clock;
    }

    public ConversationLineage lineage(ConversationId conversationId) {
        return new ConversationLineage(forks.find(conversationId), forks.children(conversationId));
    }

    /** 루트까지 조상과 모든 자손을 반환한다. 순환은 100단계에서 중단. */
    public LineageTree lineageTree(ConversationId conversationId) {
        List<ConversationFork> ancestors = new ArrayList<>();
        ConversationId cursor = conversationId;
        for (int depth = 0; depth < 100; depth++) {
            Optional<ConversationFork> parent = forks.find(cursor);
            if (parent.isEmpty()) {
                break;
            }
            ancestors.add(parent.get());
            cursor = parent.get().parentConversationId();
        }
        List<ConversationFork> descendants = new ArrayList<>();
        List<ConversationId> queue = new ArrayList<>(List.of(conversationId));
        for (int index = 0; index < queue.size() && descendants.size() < 1_000; index++) {
            List<ConversationFork> children = forks.children(queue.get(index));
            descendants.addAll(children);
            children.forEach(child -> queue.add(child.childConversationId()));
        }
        return new LineageTree(ancestors, descendants);
    }

    public ConversationId fork(ConversationId sourceId, UUID throughMessageId) {
        ConversationExportResponse source = exportService.export(sourceId);
        List<ConversationImportRequest.Message> selected = new ArrayList<>();
        List<UUID> sourceMessageIds = new ArrayList<>();
        boolean reached = false;
        for (ConversationExportResponse.Message message : source.messages()) {
            selected.add(new ConversationImportRequest.Message(message.role().toLowerCase(), message.content()));
            sourceMessageIds.add(message.messageId());
            if (message.messageId().equals(throughMessageId)) {
                reached = true;
                break;
            }
        }
        if (!reached) {
            throw new IllegalArgumentException("through message is not in conversation: " + throughMessageId);
        }
        if (selected.size() % 2 != 0) {
            throw new IllegalArgumentException("fork point must be an assistant message");
        }
        String title = source.conversation().title() == null
                ? "fork"
                : source.conversation().title() + " (fork)";
        if (title.length() > 200) {
            title = title.substring(0, 200);
        }
        List<ConversationImportRequest.Attachment> copiedAttachments = source.attachments().stream()
                .map(attachment -> new ConversationImportRequest.Attachment(
                        attachment.filename(), attachment.mediaType(), attachment.content()))
                .toList();
        ConversationId childId = exportService.importConversation(new ConversationImportRequest(
                source.conversation().workspaceId(),
                source.conversation().agentId(),
                title,
                selected,
                copiedAttachments));
        Map<UUID, UUID> copiedIds = copiedMessageIds(childId, sourceMessageIds);
        UUID childThrough = copiedIds.get(throughMessageId);
        if (childThrough == null) {
            throw new IllegalStateException("fork copied message mapping missing");
        }
        Instant now = clock.instant();
        forks.save(new ConversationFork(
                childId, sourceId, new aiops.target.chat.conversation.domain.MessageId(childThrough), now));
        copySummary(source, copiedIds, childId);
        return childId;
    }

    public record ConversationLineage(Optional<ConversationFork> parent, List<ConversationFork> children) {}

    public record LineageTree(List<ConversationFork> ancestors, List<ConversationFork> descendants) {}

    private Map<UUID, UUID> copiedMessageIds(ConversationId childId, List<UUID> sourceIds) {
        List<Message> copied = new ArrayList<>();
        Optional<String> token = Optional.empty();
        do {
            MessagePage page = messages.listMessages(childId, 100, token);
            copied.addAll(page.items());
            token = page.nextPageToken();
        } while (token.isPresent());
        Map<UUID, UUID> mapping = new HashMap<>();
        for (int index = 0; index < Math.min(copied.size(), sourceIds.size()); index++) {
            mapping.put(sourceIds.get(index), copied.get(index).id().value());
        }
        return mapping;
    }

    private void copySummary(ConversationExportResponse source, Map<UUID, UUID> copiedIds, ConversationId childId) {
        ConversationExportResponse.Summary summary = source.summary();
        if (summary == null || summary.throughMessageId() == null) {
            return;
        }
        UUID childThrough = copiedIds.get(summary.throughMessageId());
        if (childThrough == null) {
            return;
        }
        summaries.save(new ConversationSummaryRecord(
                childId,
                summary.content(),
                new aiops.target.chat.conversation.domain.MessageId(childThrough),
                clock.instant(),
                summary.generator(),
                summary.promptVersion()));
    }
}
