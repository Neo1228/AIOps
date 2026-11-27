package aiops.target.llmgateway.invocation.domain;

/** 모델 응답 종료 이유. 계약 {@code ModelInvocation.finish_reason} (ContractConformanceTests 검사). */
public enum FinishReason {
    /** 자연 종료 또는 정지 시퀀스. */
    STOP,
    /** 툴 호출 요청. 응답 content는 null. */
    TOOL_CALLS,
    /** 최대 출력 토큰 도달. */
    LENGTH
}
