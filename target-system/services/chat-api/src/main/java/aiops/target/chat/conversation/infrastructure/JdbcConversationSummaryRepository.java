package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationSummaryRecord;
import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import aiops.target.chat.conversation.domain.MessageId;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** {@code conversation_summary} 테이블 저장소. 대화당 1건 upsert. */
@Repository
public class JdbcConversationSummaryRepository implements ConversationSummaryRepository {

    private final JdbcClient jdbcClient;

    public JdbcConversationSummaryRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<ConversationSummaryRecord> find(ConversationId conversationId) {
        return jdbcClient
                .sql("""
                        SELECT conversation_id, content, through_message_id, updated_at, generator, prompt_version
                        FROM conversation_summary
                        WHERE conversation_id = :conversationId
                        """)
                .param("conversationId", conversationId.value())
                .query((rs, rowNum) -> new ConversationSummaryRecord(
                        new ConversationId(rs.getObject("conversation_id", UUID.class)),
                        rs.getString("content"),
                        new MessageId(rs.getObject("through_message_id", UUID.class)),
                        rs.getObject("updated_at", OffsetDateTime.class).toInstant(),
                        rs.getString("generator"),
                        rs.getInt("prompt_version")))
                .optional();
    }

    @Override
    public int deleteUpdatedBefore(Instant cutoff) {
        return jdbcClient
                .sql("DELETE FROM conversation_summary WHERE updated_at < :cutoff")
                .param("cutoff", cutoff.atOffset(ZoneOffset.UTC))
                .update();
    }

    @Override
    public void save(ConversationSummaryRecord summary) {
        jdbcClient
                .sql("""
                        INSERT INTO conversation_summary (
                            conversation_id, content, through_message_id, updated_at, generator, prompt_version)
                        VALUES (
                            :conversationId, :content, :throughMessageId, :updatedAt, :generator, :promptVersion)
                        ON CONFLICT (conversation_id) DO UPDATE
                        SET content = EXCLUDED.content,
                            through_message_id = EXCLUDED.through_message_id,
                            updated_at = EXCLUDED.updated_at,
                            generator = EXCLUDED.generator,
                            prompt_version = EXCLUDED.prompt_version
                        """)
                .param("conversationId", summary.conversationId().value())
                .param("content", summary.content())
                .param("throughMessageId", summary.throughMessageId().value())
                .param("updatedAt", summary.updatedAt().atOffset(ZoneOffset.UTC))
                .param("generator", summary.generator())
                .param("promptVersion", summary.promptVersion())
                .update();
    }
}
