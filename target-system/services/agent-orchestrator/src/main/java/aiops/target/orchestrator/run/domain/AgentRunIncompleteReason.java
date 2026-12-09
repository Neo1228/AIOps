package aiops.target.orchestrator.run.domain;

/** status=INCOMPLETE 사유. 보상은 해제 대신 실제 사용량 capture. 근거: OpenAI Responses {@code incomplete_details.reason}. */
public enum AgentRunIncompleteReason {
    /** 새 스텝 시작 전 max_steps 도달. output = 툴 없는 최종 호출 1회의 응답, 툴 결과가 없거나 호출 실패면 없음. */
    MAX_STEPS_EXCEEDED,
    /** 최종 응답의 finish_reason LENGTH (모델 출력 토큰 한도 도달). output = 잘린 응답. */
    OUTPUT_LIMIT_REACHED
}
