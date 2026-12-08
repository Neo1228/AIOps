package aiops.target.toolruntime.execution.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.Optional;

/** 멱등 기록 저장 포트. 완료(COMPLETED) 결과만 보관, 실패·timeout 요청의 키는 해제(같은 키 재시도 허용). */
public interface IdempotencyStore {

    /**
     * 키 선점 (원자 동작). 미사용·만료 키면 처리 중 기록 생성 후 빈 값, 사용 중 키면 기존 기록.
     *
     * @param now 만료 판정 기준 시각
     */
    Optional<IdempotencyRecord> claim(IdempotencyKey key, ToolExecutionRequest request, Instant now);

    /** 처리 중 기록에 완료 결과 저장. */
    void complete(IdempotencyKey key, ToolExecutionRequest request, ToolExecution execution, Instant now);

    /** 기록 삭제: 실패·timeout·입력 오류 요청의 키 해제. */
    void release(IdempotencyKey key);
}
