package aiops.target.chat.conversation.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.util.List;
import java.util.Optional;

/**
 * 메시지 저장소 포트. 갱신 메서드는 호출자 트랜잭션 안에서 실행, 전이 이력({@code message_status_history}) 함께 기록.
 *
 * <p>근거: docs/guides/design-conventions.md §4 저장 규칙.
 */
public interface MessageRepository {

    /** 대화 안 멱등 키의 메시지 전송 조회. */
    Optional<MessageExchange> findExchange(ConversationId conversationId, IdempotencyKey idempotencyKey);

    /**
     * 메시지 전송 저장: 사용자 메시지, 어시스턴트 메시지, 생성 이력.
     *
     * @param reason 생성을 일으킨 동작 (operationId)
     * @return 저장 여부. 같은 대화·같은 멱등 키의 전송 존재 시 false (저장 없음)
     */
    boolean addExchange(MessageExchange exchange, String reason);

    /**
     * 조건부 상태 전이 저장: {@code status = expectedStatus AND version = message.version()}일 때만 갱신, 버전 증가, 이력 기록.
     *
     * @param reason 전이를 일으킨 동작 (operationId)
     * @return 갱신 여부. 갱신 행 0이면 false (동시성 충돌)
     */
    boolean update(Message message, MessageStatus expectedStatus, String reason);

    /** Agent Run 입력 맥락: 사용자 메시지와 COMPLETED 어시스턴트 메시지 중 최근 limit건 (생성 순). */
    List<Message> listConversationContext(ConversationId conversationId, int limit);

    /**
     * 대화 메시지 페이지 (생성 시각 오름차순).
     *
     * @param pageToken 직전 페이지의 nextPageToken. 빈 값이면 첫 페이지
     * @throws InvalidPageTokenException 해석 불가 pageToken
     */
    MessagePage listMessages(ConversationId conversationId, int pageSize, Optional<String> pageToken);
}
