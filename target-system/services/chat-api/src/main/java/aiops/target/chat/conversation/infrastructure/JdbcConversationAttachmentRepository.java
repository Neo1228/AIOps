package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.AttachmentSearchHit;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationAttachmentRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** {@code conversation_attachment} 저장소. */
@Repository
public class JdbcConversationAttachmentRepository implements ConversationAttachmentRepository {

    private final JdbcClient jdbcClient;

    public JdbcConversationAttachmentRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public List<ConversationAttachment> list(ConversationId conversationId) {
        return jdbcClient
                .sql("""
                        SELECT attachment_id, conversation_id, filename, media_type, content, created_at
                        FROM conversation_attachment
                        WHERE conversation_id = :conversationId
                        ORDER BY created_at, attachment_id
                        """)
                .param("conversationId", conversationId.value())
                .query((rs, rowNum) -> new ConversationAttachment(
                        new AttachmentId(rs.getObject("attachment_id", UUID.class)),
                        new ConversationId(rs.getObject("conversation_id", UUID.class)),
                        rs.getString("filename"),
                        rs.getString("media_type"),
                        rs.getString("content"),
                        rs.getObject("created_at", OffsetDateTime.class).toInstant()))
                .list();
    }

    @Override
    public Optional<ConversationAttachment> find(ConversationId conversationId, AttachmentId attachmentId) {
        return jdbcClient
                .sql("""
                        SELECT attachment_id, conversation_id, filename, media_type, content, created_at
                        FROM conversation_attachment
                        WHERE conversation_id = :conversationId AND attachment_id = :attachmentId
                        """)
                .param("conversationId", conversationId.value())
                .param("attachmentId", attachmentId.value())
                .query((rs, rowNum) -> new ConversationAttachment(
                        new AttachmentId(rs.getObject("attachment_id", UUID.class)),
                        new ConversationId(rs.getObject("conversation_id", UUID.class)),
                        rs.getString("filename"),
                        rs.getString("media_type"),
                        rs.getString("content"),
                        rs.getObject("created_at", OffsetDateTime.class).toInstant()))
                .optional();
    }

    @Override
    public boolean add(ConversationAttachment attachment) {
        return jdbcClient
                        .sql("""
                                INSERT INTO conversation_attachment (
                                    attachment_id, conversation_id, filename, media_type, content, created_at)
                                VALUES (:id, :conversationId, :filename, :mediaType, :content, :createdAt)
                                """)
                        .param("id", attachment.id().value())
                        .param("conversationId", attachment.conversationId().value())
                        .param("filename", attachment.filename())
                        .param("mediaType", attachment.mediaType())
                        .param("content", attachment.content())
                        .param("createdAt", attachment.createdAt().atOffset(ZoneOffset.UTC))
                        .update()
                == 1;
    }

    @Override
    public boolean update(ConversationAttachment attachment) {
        return jdbcClient
                        .sql("""
                                UPDATE conversation_attachment
                                SET filename = :filename, media_type = :mediaType, content = :content
                                WHERE conversation_id = :conversationId AND attachment_id = :attachmentId
                                """)
                        .param("filename", attachment.filename())
                        .param("mediaType", attachment.mediaType())
                        .param("content", attachment.content())
                        .param("conversationId", attachment.conversationId().value())
                        .param("attachmentId", attachment.id().value())
                        .update()
                == 1;
    }

    @Override
    public List<AttachmentSearchHit> search(ConversationId conversationId, String query, int limit) {
        return jdbcClient
                .sql("""
                        WITH search_query AS (SELECT plainto_tsquery('simple', :query) AS q)
                        SELECT attachment_id, filename, media_type,
                               ts_rank_cd(content_search, search_query.q) AS rank,
                               ts_headline('simple', content, search_query.q,
                                   'MaxFragments=1,MaxWords=30,MinWords=8') AS snippet
                        FROM conversation_attachment, search_query
                        WHERE conversation_id = :conversationId AND content_search @@ search_query.q
                        ORDER BY rank DESC, created_at DESC
                        LIMIT :limit
                        """)
                .param("conversationId", conversationId.value())
                .param("query", query)
                .param("limit", limit)
                .query((rs, rowNum) -> new AttachmentSearchHit(
                        new AttachmentId(rs.getObject("attachment_id", UUID.class)),
                        rs.getString("filename"),
                        rs.getString("media_type"),
                        rs.getString("snippet"),
                        rs.getDouble("rank")))
                .list();
    }

    @Override
    public boolean delete(ConversationId conversationId, AttachmentId attachmentId) {
        return jdbcClient
                        .sql("""
                                DELETE FROM conversation_attachment
                                WHERE conversation_id = :conversationId AND attachment_id = :attachmentId
                                """)
                        .param("conversationId", conversationId.value())
                        .param("attachmentId", attachmentId.value())
                        .update()
                == 1;
    }
}
