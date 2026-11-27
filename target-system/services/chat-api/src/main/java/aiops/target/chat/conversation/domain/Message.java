package aiops.target.chat.conversation.domain;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.Objects;
import java.util.Optional;

/**
 * 대화 안의 발화 하나. 상태 전이는 도메인 메서드로만 수행 (전이 표: {@link MessageStatus}).
 *
 * <p>불변식: 사용자 메시지는 {@code ACCEPTED} + 내용 보유. 어시스턴트 메시지는 {@code IN_PROGRESS}(내용·오류 없음),
 * {@code COMPLETED}(내용 보유), {@code FAILED}(오류 보유). 종료 시각은 어시스턴트 종료 상태에서만 존재.
 */
public final class Message {

    private static final String ENTITY = "Message";

    private final MessageId id;
    private final ConversationId conversationId;
    private final MessageRole role;
    private final Instant createdAt;
    private final long version;
    private MessageStatus status;
    private String content;
    private AgentRunId runId;
    private MessageError error;
    private Instant completedAt;

    private Message(
            MessageId id,
            ConversationId conversationId,
            MessageRole role,
            MessageStatus status,
            String content,
            AgentRunId runId,
            MessageError error,
            Instant createdAt,
            Instant completedAt,
            long version) {
        this.id = Objects.requireNonNull(id, "id must not be null");
        this.conversationId = Objects.requireNonNull(conversationId, "conversationId must not be null");
        this.role = Objects.requireNonNull(role, "role must not be null");
        this.status = Objects.requireNonNull(status, "status must not be null");
        this.createdAt = Objects.requireNonNull(createdAt, "createdAt must not be null");
        this.content = content;
        this.runId = runId;
        this.error = error;
        this.completedAt = completedAt;
        this.version = version;
        requireConsistent();
    }

    /** 새 사용자 메시지 (ACCEPTED). */
    public static Message accept(MessageId id, ConversationId conversationId, MessageContent content, Instant now) {
        Objects.requireNonNull(content, "content must not be null");
        return new Message(
                id,
                conversationId,
                MessageRole.USER,
                MessageStatus.ACCEPTED,
                content.value(),
                null,
                null,
                now,
                null,
                0);
    }

    /** 새 어시스턴트 메시지 (IN_PROGRESS). 내용은 Agent Run 종료 후 기록. */
    public static Message startResponse(MessageId id, ConversationId conversationId, Instant now) {
        return new Message(
                id, conversationId, MessageRole.ASSISTANT, MessageStatus.IN_PROGRESS, null, null, null, now, null, 0);
    }

    /** 저장된 상태 복원 (저장소 전용). */
    public static Message restore(
            MessageId id,
            ConversationId conversationId,
            MessageRole role,
            MessageStatus status,
            String content,
            AgentRunId runId,
            MessageError error,
            Instant createdAt,
            Instant completedAt,
            long version) {
        return new Message(id, conversationId, role, status, content, runId, error, createdAt, completedAt, version);
    }

    /** 응답 완료: Agent Run 출력 기록. IN_PROGRESS에서만 허용. */
    public void complete(AgentRunId runId, String content, Instant now) {
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(content, "content must not be null");
        close(MessageStatus.COMPLETED, now);
        this.runId = runId;
        this.content = content;
    }

    /** 응답 실패: 최종 오류 기록. Run 생성 이후 실패면 runId 기록. IN_PROGRESS에서만 허용. */
    public void fail(MessageError error, Optional<AgentRunId> runId, Instant now) {
        Objects.requireNonNull(error, "error must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        close(MessageStatus.FAILED, now);
        this.error = error;
        this.runId = runId.orElse(null);
    }

    private void close(MessageStatus next, Instant now) {
        Objects.requireNonNull(now, "now must not be null");
        if (!status.canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, id.toString(), status, next);
        }
        this.status = next;
        this.completedAt = now;
    }

    private void requireConsistent() {
        boolean consistent = switch (status) {
            case ACCEPTED -> role == MessageRole.USER && content != null && error == null && completedAt == null;
            case IN_PROGRESS ->
                role == MessageRole.ASSISTANT && content == null && error == null && completedAt == null;
            case COMPLETED ->
                role == MessageRole.ASSISTANT
                        && content != null
                        && runId != null
                        && error == null
                        && completedAt != null;
            case FAILED -> role == MessageRole.ASSISTANT && content == null && error != null && completedAt != null;
        };
        if (!consistent) {
            throw new IllegalArgumentException("inconsistent message state: role=" + role + ", status=" + status);
        }
    }

    public MessageId id() {
        return id;
    }

    public ConversationId conversationId() {
        return conversationId;
    }

    public MessageRole role() {
        return role;
    }

    public MessageStatus status() {
        return status;
    }

    /** 내용. 어시스턴트 IN_PROGRESS·FAILED이면 빈 값. */
    public Optional<String> content() {
        return Optional.ofNullable(content);
    }

    /** 어시스턴트 메시지를 만든 Agent Run. */
    public Optional<AgentRunId> runId() {
        return Optional.ofNullable(runId);
    }

    /** status=FAILED 전용 최종 오류. */
    public Optional<MessageError> error() {
        return Optional.ofNullable(error);
    }

    public Instant createdAt() {
        return createdAt;
    }

    /** 어시스턴트 메시지 종료 시각. */
    public Optional<Instant> completedAt() {
        return Optional.ofNullable(completedAt);
    }

    /** 저장 시점 버전. 조건부 갱신의 비교 값. */
    public long version() {
        return version;
    }
}
