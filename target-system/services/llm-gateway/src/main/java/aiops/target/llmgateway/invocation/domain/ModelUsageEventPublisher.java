package aiops.target.llmgateway.invocation.domain;

import java.util.Optional;

/**
 * 포트: {@link ModelUsageRecorded} 이벤트 발행 (프로세스 경계 밖 의존).
 *
 * <p>발행 실패 시 예외 대신 로그·지표 기록: 사용자 응답 실패로 전파 금지. 발행 유실 대응(Outbox)은 Phase 5.
 */
public interface ModelUsageEventPublisher {

    /** traceparent는 메시지 속성으로 전달, 없으면 생략. */
    void publish(ModelUsageRecorded event, Optional<Traceparent> traceparent);
}
