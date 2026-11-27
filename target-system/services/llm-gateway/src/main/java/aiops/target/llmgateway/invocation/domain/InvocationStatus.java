package aiops.target.llmgateway.invocation.domain;

/**
 * 모델 호출 상태. 계약 contracts/http/common.yaml {@code InvocationStatus} (ContractConformanceTests 검사).
 *
 * <p>Phase 0은 호출 저장 없이 응답·로그로만 기록: 응답 본문은 항상 {@link #COMPLETED}, 실패는 Problem 응답과 로그
 * {@code status} 값({@link #FAILED}, {@link #TIMED_OUT})으로 구분.
 */
public enum InvocationStatus {
    IN_PROGRESS,
    COMPLETED,
    FAILED,
    TIMED_OUT
}
