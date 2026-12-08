package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationPage;
import aiops.target.chat.conversation.domain.ConversationPageToken;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.kernel.IdempotencyKey;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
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
                .sql(SELECT_COLUMNS + "WHERE conversation_id = :id AND deleted_at IS NULL")
                .param("id", id.value())
                .query((rs, rowNum) -> toConversation(rs))
                .optional();
    }

    @Override
    public Optional<Conversation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return jdbcClient
                .sql(SELECT_COLUMNS + "WHERE idempotency_key = :idempotencyKey AND deleted_at IS NULL")
                .param("idempotencyKey", idempotencyKey.value())
                .query((rs, rowNum) -> toConversation(rs))
                .optional();
    }

    @Override
    public ConversationPage search(
            WorkspaceId workspaceId,
            String query,
            Optional<ConversationPageToken> cursor,
            int limit,
            boolean includeDeleted) {
        StringBuilder sql = new StringBuilder(SELECT_COLUMNS)
                .append("WHERE workspace_id = :workspaceId")
                .append(includeDeleted ? "" : " AND deleted_at IS NULL");
        if (query != null && !query.isBlank()) {
            sql.append("""
                     AND (title ILIKE :pattern OR EXISTS (
                         SELECT 1 FROM message m
                         WHERE m.conversation_id = conversation.conversation_id
                           AND m.content ILIKE :pattern))
                    """);
        }
        cursor.ifPresent(token -> sql.append(" AND (created_at, conversation_id) < (:cursorAt, :cursorId)"));
        sql.append(" ORDER BY created_at DESC, conversation_id DESC LIMIT :limit");
        var spec = jdbcClient
                .sql(sql.toString())
                .param("workspaceId", workspaceId.value())
                .param("limit", limit + 1);
        if (query != null && !query.isBlank()) {
            spec = spec.param("pattern", "%" + query + "%");
        }
        if (cursor.isPresent()) {
            spec = spec.param("cursorAt", cursor.get().createdAt().atOffset(ZoneOffset.UTC))
                    .param("cursorId", cursor.get().conversationId().value());
        }
        List<Conversation> found =
                new ArrayList<>(spec.query((rs, rowNum) -> toConversation(rs)).list());
        if (found.size() <= limit) {
            return new ConversationPage(found, Optional.empty());
        }
        Conversation last = found.get(limit - 1);
        String next = new ConversationPageToken(last.createdAt(), last.id()).encode();
        return new ConversationPage(found.subList(0, limit), Optional.of(next));
    }

    @Override
    public boolean restore(ConversationId conversationId) {
        return jdbcClient.sql("""
                                UPDATE conversation SET deleted_at = NULL
                                WHERE conversation_id = :id AND deleted_at IS NOT NULL
                                """).param("id", conversationId.value()).update() == 1;
    }

    @Override
    public boolean softDelete(ConversationId conversationId) {
        return jdbcClient
                        .sql("""
                                UPDATE conversation SET deleted_at = :deletedAt
                                WHERE conversation_id = :id AND deleted_at IS NULL
                                """)
                        .param("deletedAt", OffsetDateTime.now(ZoneOffset.UTC))
                        .param("id", conversationId.value())
                        .update()
                == 1;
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
