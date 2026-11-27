package aiops.target.orchestrator.run.domain;

/** 모델 호출 메시지 역할 (llm-gateway {@code ModelMessage.role}). */
public enum ModelMessageRole {
    SYSTEM,
    USER,
    ASSISTANT,
    TOOL
}
