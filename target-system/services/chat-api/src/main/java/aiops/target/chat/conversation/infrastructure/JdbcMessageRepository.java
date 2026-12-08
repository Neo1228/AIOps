package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.InvalidPageTokenException;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageError;
import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessagePage;
import aiops.target.chat.conversation.domain.MessageRepository;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.telemetry.CurrentTrace;
import java.nio.charset.StandardCharsets;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/**
 * {@code message}·{@code message_status_history} 테이블 저장소.
 *
 * <p>상태 전이: {@code WHERE status = :from AND version = :version} 조건부 UPDATE (design-conventions §4). 전송 멱등 키 중복:
 * 사용자 메시지 INSERT의 {@code ON CONFLICT DO NOTHING}, 같은 키 동시 INSERT는 unique 인덱스 대기 후 0행. 페이지 커서:
 * {@code (created_at, sequence_number)} keyset, 토큰은 base64url 문자열.
 */
@Repository
public class JdbcMessageRepository implements MessageRepository {

    private static final String SELECT_COLUMNS = """
            SELECT message_id, sequence_number, conversation_id, role, status, content, run_id, error_code,
                   error_message, error_http_status, created_at, completed_at, version
            FROM message
            """;

    private final JdbcClient jdbcClient;

    public JdbcMessageRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<MessageExchange> findExchange(ConversationId conversationId, IdempotencyKey idempotencyKey) {
        Optional<MessageRow> user = jdbcClient
                .sql(SELECT_COLUMNS + "WHERE conversation_id = :conversationId AND idempotency_key = :key")
                .param("conversationId", conversationId.value())
                .param("key", idempotencyKey.value())
                .query((rs, rowNum) -> MessageRow.from(rs))
                .optional();
        return user.map(row -> new MessageExchange(
                idempotencyKey,
                row.toDomain(),
                jdbcClient
                        .sql(SELECT_COLUMNS + "WHERE reply_to_message_id = :userMessageId")
                        .param("userMessageId", row.messageId())
                        .query((rs, rowNum) -> MessageRow.from(rs).toDomain())
                        .single()));
    }

    @Override
    public boolean addExchange(MessageExchange exchange, String reason) {
        Message user = exchange.userMessage();
        Message assistant = exchange.assistantMessage();
        int inserted = insert(user, exchange.idempotencyKey().value(), null);
        if (inserted == 0) {
            return false;
        }
        insert(assistant, null, user.id().value());
        insertHistory(user.id(), null, user.status(), reason, user.createdAt());
        insertHistory(assistant.id(), null, assistant.status(), reason, assistant.createdAt());
        return true;
    }

    @Override
    public boolean update(Message message, MessageStatus expectedStatus, String reason) {
        int updated = jdbcClient
                .sql("""
                        UPDATE message
                        SET status = :status,
                            content = :content,
                            run_id = :runId,
                            error_code = :errorCode,
                            error_message = :errorMessage,
                            error_http_status = :errorHttpStatus,
                            completed_at = :completedAt,
                            version = version + 1
                        WHERE message_id = :id
                          AND status = :expectedStatus
                          AND version = :version
                        """)
                .param("status", message.status().name())
                .param("content", message.content().orElse(null))
                .param("runId", message.runId().map(AgentRunId::value).orElse(null))
                .param("errorCode", message.error().map(e -> e.code().name()).orElse(null))
                .param(
                        "errorMessage",
                        message.error().map(MessageError::message).orElse(null))
                .param(
                        "errorHttpStatus",
                        message.error().map(MessageError::httpStatus).orElse(null))
                .param(
                        "completedAt",
                        message.completedAt().map(JdbcMessageRepository::utc).orElse(null))
                .param("id", message.id().value())
                .param("expectedStatus", expectedStatus.name())
                .param("version", message.version())
                .update();
        if (updated == 0) {
            return false;
        }
        Instant occurredAt = message.completedAt()
                .orElseThrow(
                        () -> new IllegalStateException("transition target must be terminal: " + message.status()));
        insertHistory(message.id(), expectedStatus, message.status(), reason, occurredAt);
        return true;
    }

    @Override
    public List<Message> listConversationContext(ConversationId conversationId, int limit) {
        List<Message> latestFirst = jdbcClient
                .sql(SELECT_COLUMNS + """
                        WHERE conversation_id = :conversationId
                          AND (role = 'USER' OR status = 'COMPLETED')
                        ORDER BY created_at DESC, sequence_number DESC
                        LIMIT :limit
                        """)
                .param("conversationId", conversationId.value())
                .param("limit", limit)
                .query((rs, rowNum) -> MessageRow.from(rs).toDomain())
                .list();
        return latestFirst.reversed();
    }

    @Override
    public MessagePage listMessages(ConversationId conversationId, int pageSize, Optional<String> pageToken) {
        if (pageSize < 1) {
            throw new IllegalArgumentException("pageSize must be positive");
        }
        Optional<Cursor> after = pageToken.map(Cursor::decode);
        List<MessageRow> rows = jdbcClient
                .sql(SELECT_COLUMNS + """
                        WHERE conversation_id = :conversationId
                          AND (CAST(:afterCreatedAt AS timestamptz) IS NULL
                               OR (created_at, sequence_number) > (:afterCreatedAt, :afterSequence))
                        ORDER BY created_at, sequence_number
                        LIMIT :limit
                        """)
                .param("conversationId", conversationId.value())
                .param("afterCreatedAt", after.map(c -> utc(c.createdAt())).orElse(null))
                .param("afterSequence", after.map(Cursor::sequenceNumber).orElse(0L))
                .param("limit", pageSize + 1)
                .query((rs, rowNum) -> MessageRow.from(rs))
                .list();
        List<MessageRow> page = rows.subList(0, Math.min(pageSize, rows.size()));
        Optional<String> next = rows.size() > pageSize
                ? Optional.of(new Cursor(
                                page.getLast().createdAt().toInstant(),
                                page.getLast().sequenceNumber())
                        .encode())
                : Optional.empty();
        return new MessagePage(page.stream().map(MessageRow::toDomain).toList(), next);
    }

    private int insert(Message message, String idempotencyKey, UUID replyTo) {
        return jdbcClient
                .sql("""
                        INSERT INTO message (
                            message_id, conversation_id, role, status, content, run_id, error_code, error_message,
                            idempotency_key, reply_to_message_id, created_at, completed_at, version)
                        VALUES (
                            :id, :conversationId, :role, :status, :content, :runId, NULL, NULL,
                            :idempotencyKey, :replyTo, :createdAt, :completedAt, :version)
                        ON CONFLICT (conversation_id, idempotency_key) DO NOTHING
                        """)
                .param("id", message.id().value())
                .param("conversationId", message.conversationId().value())
                .param("role", message.role().name())
                .param("status", message.status().name())
                .param("content", message.content().orElse(null))
                .param("idempotencyKey", idempotencyKey)
                .param("replyTo", replyTo)
                .param("createdAt", utc(message.createdAt()))
                .param(
                        "completedAt",
                        message.completedAt().map(JdbcMessageRepository::utc).orElse(null))
                .param("runId", message.runId().map(AgentRunId::value).orElse(null))
                .param("version", message.version())
                .update();
    }

    private void insertHistory(MessageId id, MessageStatus from, MessageStatus to, String reason, Instant occurredAt) {
        jdbcClient
                .sql("""
                        INSERT INTO message_status_history (message_id, from_status, to_status, reason, occurred_at, trace_id)
                        VALUES (:id, :fromStatus, :toStatus, :reason, :occurredAt, :traceId)
                        """)
                .param("id", id.value())
                .param("fromStatus", from == null ? null : from.name())
                .param("toStatus", to.name())
                .param("reason", reason)
                .param("occurredAt", utc(occurredAt))
                .param("traceId", CurrentTrace.traceIdOrNull())
                .update();
    }

    private static OffsetDateTime utc(Instant instant) {
        return instant.atOffset(ZoneOffset.UTC);
    }

    /** 페이지 커서: 직전 페이지 마지막 메시지의 생성 시각(마이크로초)과 순번. */
    record Cursor(Instant createdAt, long sequenceNumber) {

        String encode() {
            long micros = ChronoUnit.MICROS.between(Instant.EPOCH, createdAt);
            return Base64.getUrlEncoder()
                    .withoutPadding()
                    .encodeToString((micros + ":" + sequenceNumber).getBytes(StandardCharsets.US_ASCII));
        }

        static Cursor decode(String token) {
            try {
                String raw = new String(Base64.getUrlDecoder().decode(token), StandardCharsets.US_ASCII);
                int separator = raw.indexOf(':');
                if (separator < 1) {
                    throw new InvalidPageTokenException();
                }
                long micros = Long.parseLong(raw.substring(0, separator));
                long sequence = Long.parseLong(raw.substring(separator + 1));
                return new Cursor(Instant.EPOCH.plus(micros, ChronoUnit.MICROS), sequence);
            } catch (IllegalArgumentException | ArithmeticException | java.time.DateTimeException e) {
                throw new InvalidPageTokenException();
            }
        }
    }

    /** {@code message} 행 매핑. */
    private record MessageRow(
            UUID messageId,
            long sequenceNumber,
            UUID conversationId,
            String role,
            String status,
            String content,
            UUID runId,
            String errorCode,
            String errorMessage,
            Integer errorHttpStatus,
            OffsetDateTime createdAt,
            OffsetDateTime completedAt,
            long version) {

        static MessageRow from(ResultSet rs) throws SQLException {
            return new MessageRow(
                    rs.getObject("message_id", UUID.class),
                    rs.getLong("sequence_number"),
                    rs.getObject("conversation_id", UUID.class),
                    rs.getString("role"),
                    rs.getString("status"),
                    rs.getString("content"),
                    rs.getObject("run_id", UUID.class),
                    rs.getString("error_code"),
                    rs.getString("error_message"),
                    rs.getObject("error_http_status", Integer.class),
                    rs.getObject("created_at", OffsetDateTime.class),
                    rs.getObject("completed_at", OffsetDateTime.class),
                    rs.getLong("version"));
        }

        Message toDomain() {
            return Message.restore(
                    new MessageId(messageId),
                    new ConversationId(conversationId),
                    MessageRole.valueOf(role),
                    MessageStatus.valueOf(status),
                    content,
                    runId == null ? null : new AgentRunId(runId),
                    errorCode == null ? null : toError(),
                    createdAt.toInstant(),
                    completedAt == null ? null : completedAt.toInstant(),
                    version);
        }

        /** 상태 미기록 이전 행(error_http_status NULL)은 오류 코드의 대표 상태로 대체. */
        private MessageError toError() {
            MessageErrorCode code = MessageErrorCode.valueOf(errorCode);
            return new MessageError(
                    code, errorMessage, errorHttpStatus == null ? code.representativeHttpStatus() : errorHttpStatus);
        }
    }
}
