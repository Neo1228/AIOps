package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.ConversationFork;
import aiops.target.chat.conversation.domain.ConversationForkRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.MessageId;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** {@code conversation_fork} 저장소. */
@Repository
public class JdbcConversationForkRepository implements ConversationForkRepository {

    private final JdbcClient jdbcClient;

    public JdbcConversationForkRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<ConversationFork> find(ConversationId childConversationId) {
        return jdbcClient
                .sql("""
                        SELECT child_conversation_id, parent_conversation_id, through_message_id, created_at
                        FROM conversation_fork WHERE child_conversation_id = :id
                        """)
                .param("id", childConversationId.value())
                .query((rs, rowNum) -> toFork(rs))
                .optional();
    }

    @Override
    public List<ConversationFork> children(ConversationId parentConversationId) {
        return jdbcClient
                .sql("""
                        SELECT child_conversation_id, parent_conversation_id, through_message_id, created_at
                        FROM conversation_fork WHERE parent_conversation_id = :id
                        ORDER BY created_at
                        """)
                .param("id", parentConversationId.value())
                .query((rs, rowNum) -> toFork(rs))
                .list();
    }

    @Override
    public void save(ConversationFork fork) {
        jdbcClient
                .sql("""
                        INSERT INTO conversation_fork (
                            child_conversation_id, parent_conversation_id, through_message_id, created_at)
                        VALUES (:child, :parent, :through, :createdAt)
                        ON CONFLICT (child_conversation_id) DO NOTHING
                        """)
                .param("child", fork.childConversationId().value())
                .param("parent", fork.parentConversationId().value())
                .param("through", fork.throughMessageId().value())
                .param("createdAt", fork.createdAt().atOffset(ZoneOffset.UTC))
                .update();
    }

    private static ConversationFork toFork(java.sql.ResultSet rs) throws java.sql.SQLException {
        return new ConversationFork(
                new ConversationId(rs.getObject("child_conversation_id", UUID.class)),
                new ConversationId(rs.getObject("parent_conversation_id", UUID.class)),
                new MessageId(rs.getObject("through_message_id", UUID.class)),
                rs.getObject("created_at", OffsetDateTime.class).toInstant());
    }
}
