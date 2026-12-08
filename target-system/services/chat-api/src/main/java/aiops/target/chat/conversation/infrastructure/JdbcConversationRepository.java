package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.kernel.IdempotencyKey;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** {@code conversation} 테이블 저장소. 멱등 키 중복: {@code ON CONFLICT DO NOTHING}. */
@Repository
public class JdbcConversationRepository implements ConversationRepository {

    private static final String SELECT_COLUMNS = """
            SELECT conversation_id, workspace_id, agent_id, title, idempotency_key, created_at
            FROM conversation
            """;

    private final JdbcClient jdbcClient;

    public JdbcConversationRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<Conversation> findById(ConversationId id) {
        return jdbcClient
                .sql(SELECT_COLUMNS + "WHERE conversation_id = :id")
                .param("id", id.value())
                .query((rs, rowNum) -> toConversation(rs))
                .optional();
    }

    @Override
    public Optional<Conversation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return jdbcClient
                .sql(SELECT_COLUMNS + "WHERE idempotency_key = :idempotencyKey")
                .param("idempotencyKey", idempotencyKey.value())
                .query((rs, rowNum) -> toConversation(rs))
                .optional();
    }

    @Override
    public List<Conversation> listByWorkspace(WorkspaceId workspaceId, int limit) {
        return jdbcClient
                .sql(SELECT_COLUMNS + "WHERE workspace_id = :workspaceId ORDER BY created_at DESC LIMIT :limit")
                .param("workspaceId", workspaceId.value())
                .param("limit", limit)
                .query((rs, rowNum) -> toConversation(rs))
                .list();
    }

    @Override
    public boolean add(Conversation conversation) {
        return jdbcClient
                        .sql("""
                                INSERT INTO conversation (
                                    conversation_id, workspace_id, agent_id, title, idempotency_key, created_at)
                                VALUES (:id, :workspaceId, :agentId, :title, :idempotencyKey, :createdAt)
                                ON CONFLICT (idempotency_key) DO NOTHING
                                """)
                        .param("id", conversation.id().value())
                        .param("workspaceId", conversation.workspaceId().value())
                        .param("agentId", conversation.agentId().value())
                        .param("title", conversation.title().orElse(null))
                        .param("idempotencyKey", conversation.idempotencyKey().value())
                        .param("createdAt", conversation.createdAt().atOffset(ZoneOffset.UTC))
                        .update()
                == 1;
    }

    private static Conversation toConversation(ResultSet rs) throws SQLException {
        return new Conversation(
                new ConversationId(rs.getObject("conversation_id", UUID.class)),
                new WorkspaceId(rs.getObject("workspace_id", UUID.class)),
                new AgentId(rs.getObject("agent_id", UUID.class)),
                Optional.ofNullable(rs.getString("title")),
                new IdempotencyKey(rs.getString("idempotency_key")),
                rs.getObject("created_at", OffsetDateTime.class).toInstant());
    }
}
