package aiops.target.llmgateway.invocation.domain;

/** 모델 입력 메시지 역할. 계약 {@code ModelMessage.role} (ContractConformanceTests 검사). */
public enum ModelMessageRole {
    SYSTEM,
    USER,
    ASSISTANT,
    TOOL
}
