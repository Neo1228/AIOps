package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.IdempotencyKey;
import aiops.target.chat.conversation.domain.InvalidPageTokenException;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessagePage;
import aiops.target.chat.conversation.domain.MessageRepository;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.MessageStatus;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

/**
 * 테스트 대역 메시지 저장소 (메모리). 저장 시점 상태를 복사 보관(DB 행 대응), 조건부 갱신은 status·version 비교. 삽입 순서 = 생성 순서.
 * 동시 접근은 단일 잠금으로 직렬화.
 */
public final class InMemoryMessageRepository implements MessageRepository {

    private record Stored(ConversationId conversationId, IdempotencyKey key, MessageId replyTo, Message message) {}

    private final List<Stored> rows = new ArrayList<>();

    @Override
    public synchronized Optional<MessageExchange> findExchange(
            ConversationId conversationId, IdempotencyKey idempotencyKey) {
        return rows.stream()
                .filter(r -> r.conversationId().equals(conversationId) && idempotencyKey.equals(r.key()))
                .findFirst()
                .map(user -> new MessageExchange(
                        idempotencyKey,
                        copy(user.message(), user.message().version()),
                        rows.stream()
                                .filter(r -> user.message().id().equals(r.replyTo()))
                                .map(r -> copy(r.message(), r.message().version()))
                                .findFirst()
                                .orElseThrow()));
    }

    @Override
    public synchronized boolean addExchange(MessageExchange exchange, String reason) {
        ConversationId conversationId = exchange.userMessage().conversationId();
        if (findExchange(conversationId, exchange.idempotencyKey()).isPresent()) {
            return false;
        }
        Message user = exchange.userMessage();
        Message assistant = exchange.assistantMessage();
        rows.add(new Stored(conversationId, exchange.idempotencyKey(), null, copy(user, user.version())));
        rows.add(new Stored(conversationId, null, user.id(), copy(assistant, assistant.version())));
        return true;
    }

    @Override
    public synchronized boolean update(Message message, MessageStatus expectedStatus, String reason) {
        for (int i = 0; i < rows.size(); i++) {
            Stored row = rows.get(i);
            if (row.message().id().equals(message.id())) {
                if (row.message().status() != expectedStatus || row.message().version() != message.version()) {
                    return false;
                }
                rows.set(
                        i,
                        new Stored(
                                row.conversationId(), row.key(), row.replyTo(), copy(message, message.version() + 1)));
                return true;
            }
        }
        return false;
    }

    @Override
    public synchronized List<Message> listConversationContext(ConversationId conversationId, int limit) {
        List<Message> matching = rows.stream()
                .filter(r -> r.conversationId().equals(conversationId))
                .map(Stored::message)
                .filter(m -> m.role() == MessageRole.USER || m.status() == MessageStatus.COMPLETED)
                .map(m -> copy(m, m.version()))
                .toList();
        return matching.subList(Math.max(0, matching.size() - limit), matching.size());
    }

    /** 페이지 토큰: 다음 페이지 첫 행의 대화 안 위치(10진 문자열). */
    @Override
    public synchronized MessagePage listMessages(
            ConversationId conversationId, int pageSize, Optional<String> pageToken) {
        List<Message> all = rows.stream()
                .filter(r -> r.conversationId().equals(conversationId))
                .map(r -> copy(r.message(), r.message().version()))
                .toList();
        int from;
        try {
            from = pageToken.map(Integer::parseInt).orElse(0);
        } catch (NumberFormatException e) {
            throw new InvalidPageTokenException();
        }
        int to = Math.min(all.size(), from + pageSize);
        Optional<String> next = to < all.size() ? Optional.of(Integer.toString(to)) : Optional.empty();
        return new MessagePage(all.subList(Math.min(from, all.size()), to), next);
    }

    /** 저장된 메시지 수. */
    public synchronized int size() {
        return rows.size();
    }

    private static Message copy(Message m, long version) {
        return Message.restore(
                m.id(),
                m.conversationId(),
                m.role(),
                m.status(),
                m.content().orElse(null),
                m.runId().orElse(null),
                m.error().orElse(null),
                m.createdAt(),
                m.completedAt().orElse(null),
                version);
    }
}
