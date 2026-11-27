package aiops.target.chat;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.IdempotencyKey;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.chat.conversation.infrastructure.JdbcConversationRepository;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;

/** 테스트 전용 대화 생성·정리. 실험 환경과 같은 chat DB 공유 → 무작위 식별자 사용 후 삭제. */
public final class TestConversations {

    private final JdbcConversationRepository conversations;
    private final JdbcClient jdbcClient;
    private final List<ConversationId> created = new ArrayList<>();

    public TestConversations(JdbcConversationRepository conversations, JdbcClient jdbcClient) {
        this.conversations = conversations;
        this.jdbcClient = jdbcClient;
    }

    public Conversation create(Instant now) {
        Conversation conversation = new Conversation(
                ConversationId.newId(),
                WorkspaceId.newId(),
                AgentId.newId(),
                Optional.of("it"),
                new IdempotencyKey("it-" + UUID.randomUUID()),
                now);
        conversations.add(conversation);
        created.add(conversation.id());
        return conversation;
    }

    public void deleteAll() {
        for (ConversationId id : created) {
            jdbcClient.sql("""
                            DELETE FROM message_status_history
                            WHERE message_id IN (SELECT message_id FROM message WHERE conversation_id = :id)
                            """).param("id", id.value()).update();
            jdbcClient
                    .sql("DELETE FROM message WHERE conversation_id = :id AND reply_to_message_id IS NOT NULL")
                    .param("id", id.value())
                    .update();
            jdbcClient
                    .sql("DELETE FROM message WHERE conversation_id = :id")
                    .param("id", id.value())
                    .update();
            jdbcClient
                    .sql("DELETE FROM conversation WHERE conversation_id = :id")
                    .param("id", id.value())
                    .update();
        }
        created.clear();
    }
}
