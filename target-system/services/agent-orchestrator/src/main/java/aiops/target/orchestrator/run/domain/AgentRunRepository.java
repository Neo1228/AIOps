package aiops.target.orchestrator.run.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

/**
 * Agent Run·Agent Step 저장소 포트. 상태 전이는 조건부 갱신, 전이마다 상태 이력 기록 (design-conventions §4).
 *
 * <p>{@code reason}: 전이를 일으킨 동작(operationId) 또는 오류 코드.
 */
public interface AgentRunRepository {

    /** Run과 스텝(sequence 오름차순) 조회. */
    Optional<AgentRun> findById(AgentRunId id);

    Optional<AgentRun> findByIdempotencyKey(IdempotencyKey idempotencyKey);

    /** 대사 대상: {@code updated_at <= updatedBefore}인 OUTCOME_UNKNOWN Run ID, 오래된 순 최대 {@code limit}건. */
    List<AgentRunId> listOutcomeUnknownRunIds(Instant updatedBefore, int limit);

    /** 현재 OUTCOME_UNKNOWN 상태 Run 수 (결과 미확인 게이지). */
    long countOutcomeUnknownRuns();

    /**
     * QUEUED Run 저장과 생성 이력 기록.
     *
     * @return false면 같은 멱등 키의 Run 선점 (쓰기 없음)
     */
    boolean add(AgentRun run, String reason);

    /**
     * Run 상태·필드 조건부 갱신: {@code status = expectedStatus AND version = run.version() - 1}. 상태 변경 시 이력 기록 (자기
     * 전이는 이력 생략, 스텝 행이 기록).
     *
     * @return false면 동시 전이 충돌 (쓰기 없음)
     */
    boolean update(AgentRun run, AgentRunStatus expectedStatus, String reason);

    /** IN_PROGRESS 스텝 저장과 생성 이력 기록. */
    void addStep(AgentStep step, String reason);

    /**
     * 스텝 상태·결과 조건부 갱신({@code status = expectedStatus})과 이력 기록.
     *
     * @return false면 동시 전이 충돌 (쓰기 없음)
     */
    boolean updateStep(AgentStep step, AgentStepStatus expectedStatus, String reason);
}
