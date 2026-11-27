package aiops.target.llmgateway.invocation.domain;

import java.time.Instant;
import java.util.Objects;

/**
 * 완료된 모델 호출 하나. Phase 0은 저장 없이 응답·이벤트·로그로만 기록 (target-system.md §5).
 *
 * @param id 호출 식별자
 * @param runId 요청한 Agent Run
 * @param requestModel 요청 모델 별칭
 * @param completion 제공자 응답 (응답 모델, 종료 이유, 출력, 토큰 사용량)
 * @param startedAt 제공자 호출 시작 시각
 * @param completedAt 제공자 응답 수신 시각
 */
public record ModelInvocation(
        ModelInvocationId id,
        AgentRunId runId,
        ModelAlias requestModel,
        ModelCompletion completion,
        Instant startedAt,
        Instant completedAt) {

    public ModelInvocation {
        Objects.requireNonNull(id, "id must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(requestModel, "requestModel must not be null");
        Objects.requireNonNull(completion, "completion must not be null");
        Objects.requireNonNull(startedAt, "startedAt must not be null");
        Objects.requireNonNull(completedAt, "completedAt must not be null");
        if (completedAt.isBefore(startedAt)) {
            throw new IllegalArgumentException("completedAt must not be before startedAt");
        }
    }

    /** 응답이 있는 호출의 상태. 실패 호출은 ModelInvocation 대신 예외로 표현. */
    public InvocationStatus status() {
        return InvocationStatus.COMPLETED;
    }
}
