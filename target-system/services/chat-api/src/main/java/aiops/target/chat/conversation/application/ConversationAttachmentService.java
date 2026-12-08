package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.AttachmentLimitExceededException;
import aiops.target.chat.conversation.domain.AttachmentNotFoundException;
import aiops.target.chat.conversation.domain.AttachmentSearchHit;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationAttachmentRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationNotFoundException;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.InvalidAttachmentException;
import java.time.Clock;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Objects;
import org.springframework.transaction.support.TransactionOperations;

/** 대화 첨부 업로드·조회·삭제 유스케이스. */
public final class ConversationAttachmentService {

    private final ConversationRepository conversations;
    private final ConversationAttachmentRepository attachments;
    private final TransactionOperations transactions;
    private final Clock clock;

    public ConversationAttachmentService(
            ConversationRepository conversations,
            ConversationAttachmentRepository attachments,
            TransactionOperations transactions,
            Clock clock) {
        this.conversations = Objects.requireNonNull(conversations, "conversations must not be null");
        this.attachments = Objects.requireNonNull(attachments, "attachments must not be null");
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    /**
     * 텍스트 첨부 추가. 대화당 {@value ConversationAttachment#MAX_PER_CONVERSATION}건 상한.
     *
     * @throws ConversationNotFoundException 대화 부재
     * @throws AttachmentLimitExceededException 상한 초과
     */
    public ConversationAttachment upload(
            ConversationId conversationId, String filename, String mediaType, String content) {
        requireConversation(conversationId);
        ConversationAttachment attachment = new ConversationAttachment(
                AttachmentId.newId(),
                conversationId,
                filename,
                mediaType,
                content,
                clock.instant().truncatedTo(ChronoUnit.MICROS));
        return transactions.execute(status -> {
            if (attachments.list(conversationId).size() >= ConversationAttachment.MAX_PER_CONVERSATION) {
                throw new AttachmentLimitExceededException(ConversationAttachment.MAX_PER_CONVERSATION);
            }
            if (!attachments.add(attachment)) {
                throw new IllegalStateException("attachment was not stored");
            }
            return attachment;
        });
    }

    /**
     * 첨부 본문 포함 조회.
     *
     * @throws AttachmentNotFoundException 대화에 없는 첨부
     */
    public ConversationAttachment get(ConversationId conversationId, AttachmentId attachmentId) {
        requireConversation(conversationId);
        return attachments
                .find(conversationId, attachmentId)
                .orElseThrow(() -> new AttachmentNotFoundException(attachmentId));
    }

    /**
     * 첨부 메타데이터·본문 교체. 파일명·미디어 타입·내용의 기존 검증을 재사용한다.
     *
     * @throws AttachmentNotFoundException 대화에 없는 첨부
     */
    public ConversationAttachment update(
            ConversationId conversationId,
            AttachmentId attachmentId,
            String filename,
            String mediaType,
            String content) {
        ConversationAttachment existing = get(conversationId, attachmentId);
        ConversationAttachment updated = new ConversationAttachment(
                existing.id(), existing.conversationId(), filename, mediaType, content, existing.createdAt());
        if (!attachments.update(updated)) {
            throw new AttachmentNotFoundException(attachmentId);
        }
        return updated;
    }

    /**
     * 첨부 본문 검색. query 공백·과길이 거절, limit 1~10.
     *
     * @throws InvalidAttachmentException query·limit 오류
     */
    public List<AttachmentSearchHit> search(ConversationId conversationId, String query, int limit) {
        if (query == null || query.isBlank() || query.length() > 200) {
            throw new InvalidAttachmentException("search query must be 1..200 chars");
        }
        if (limit < 1 || limit > 10) {
            throw new InvalidAttachmentException("search limit must be 1..10");
        }
        requireConversation(conversationId);
        return attachments.search(conversationId, query, limit);
    }

    /** 대화 첨부 목록 (생성 순). */
    public List<ConversationAttachment> list(ConversationId conversationId) {
        requireConversation(conversationId);
        return attachments.list(conversationId);
    }

    /**
     * 첨부 삭제.
     *
     * @throws AttachmentNotFoundException 대화에 없는 첨부
     */
    public void delete(ConversationId conversationId, AttachmentId attachmentId) {
        requireConversation(conversationId);
        if (!attachments.delete(conversationId, attachmentId)) {
            throw new AttachmentNotFoundException(attachmentId);
        }
    }

    private void requireConversation(ConversationId conversationId) {
        if (conversations.findById(conversationId).isEmpty()) {
            throw new ConversationNotFoundException(conversationId);
        }
    }
}
