package aiops.target.orchestrator.run.domain;

/** status=INCOMPLETE 사유. 보상은 해제 대신 실제 사용량 capture. 근거: OpenAI Responses {@code incomplete_details.reason}. */
public enum AgentRunIncompleteReason {
    MAX_STEPS_EXCEEDED
}
