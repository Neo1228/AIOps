package aiops.target.orchestrator.run.domain;

/**
 * 모델 응답 종료 이유 (llm-gateway {@code ModelInvocation.finish_reason}).
 *
 * <ul>
 *   <li>{@code STOP}: 최종 응답
 *   <li>{@code TOOL_CALLS}: 툴 호출 요청 (툴 호출 목록 존재)
 *   <li>{@code LENGTH}: 출력 토큰 한도 도달, 잘린 응답 → Run INCOMPLETE({@code OUTPUT_LIMIT_REACHED})
 * </ul>
 */
public enum ModelFinishReason {
    STOP,
    TOOL_CALLS,
    LENGTH
}
