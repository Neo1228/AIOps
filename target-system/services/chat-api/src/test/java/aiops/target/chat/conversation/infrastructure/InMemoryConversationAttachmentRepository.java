package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.AttachmentSearchHit;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationAttachmentRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CopyOnWriteArrayList;

/** 테스트 대역 첨부 저장소. */
public final class InMemoryConversationAttachmentRepository implements ConversationAttachmentRepository {

    private final List<ConversationAttachment> attachments = new CopyOnWriteArrayList<>();

    @Override
    public List<ConversationAttachment> list(ConversationId conversationId) {
        return attachments.stream()
                .filter(attachment -> attachment.conversationId().equals(conversationId))
                .sorted((left, right) -> left.createdAt().compareTo(right.createdAt()))
                .toList();
    }

    @Override
    public Optional<ConversationAttachment> find(ConversationId conversationId, AttachmentId attachmentId) {
        return attachments.stream()
                .filter(attachment -> attachment.conversationId().equals(conversationId)
                        && attachment.id().equals(attachmentId))
                .findFirst();
    }

    @Override
    public boolean add(ConversationAttachment attachment) {
        return attachments.add(attachment);
    }

    @Override
    public boolean update(ConversationAttachment attachment) {
        return attachments.removeIf(existing -> existing.id().equals(attachment.id())) && attachments.add(attachment);
    }

    @Override
    public List<AttachmentSearchHit> search(ConversationId conversationId, String query, int limit) {
        List<String> tokens = java.util.Arrays.stream(query.toLowerCase().split("\\s+"))
                .filter(token -> !token.isBlank())
                .toList();
        return attachments.stream()
                .filter(attachment -> attachment.conversationId().equals(conversationId))
                .map(attachment -> hit(attachment, tokens))
                .flatMap(java.util.Optional::stream)
                .sorted((left, right) -> Double.compare(right.rank(), left.rank()))
                .limit(limit)
                .toList();
    }

    private static java.util.Optional<AttachmentSearchHit> hit(ConversationAttachment attachment, List<String> tokens) {
        String content = attachment.content().toLowerCase();
        long matches = tokens.stream().filter(content::contains).count();
        if (matches == 0) {
            return java.util.Optional.empty();
        }
        int index = content.indexOf(tokens.getFirst());
        int start = Math.max(0, index - 40);
        int end = Math.min(attachment.content().length(), index + 100);
        String snippet = attachment.content().substring(start, end).replace('\n', ' ');
        return java.util.Optional.of(new AttachmentSearchHit(
                attachment.id(),
                attachment.filename(),
                attachment.mediaType(),
                (start > 0 ? "..." : "") + snippet + (end < attachment.content().length() ? "..." : ""),
                matches));
    }

    @Override
    public boolean delete(ConversationId conversationId, AttachmentId attachmentId) {
        return attachments.removeIf(attachment -> attachment.conversationId().equals(conversationId)
                && attachment.id().equals(attachmentId));
    }

    public List<ConversationAttachment> all() {
        return new ArrayList<>(attachments);
    }
}
