package aiops.target.orchestrator.run.domain;

import java.util.List;
import java.util.Objects;
import java.util.UUID;

/**
 * 모델 호출 결과 (llm-gateway {@code ModelInvocation}).
 *
 * @param invocationId 모델 호출 ID
 * @param model llm-gateway 응답 model (모델 별칭). 실제 업스트림 모델 이름은 {@code ModelUsageRecorded.response_model}
 * @param finishReason 종료 이유. TOOL_CALLS ⇔ 툴 호출 요청 존재
 * @param content 응답 본문. 툴 호출 응답이면 null
 * @param toolCalls 툴 호출 요청. 빈 목록이면 최종 응답
 * @param usage 토큰 사용량
 */
public record ModelCompletion(
        UUID invocationId,
        String model,
        ModelFinishReason finishReason,
        String content,
        List<ToolCall> toolCalls,
        TokenUsage usage) {

    public ModelCompletion {
        Objects.requireNonNull(invocationId, "invocationId must not be null");
        Objects.requireNonNull(model, "model must not be null");
        Objects.requireNonNull(finishReason, "finishReason must not be null");
        toolCalls = List.copyOf(Objects.requireNonNull(toolCalls, "toolCalls must not be null"));
        Objects.requireNonNull(usage, "usage must not be null");
        if ((finishReason == ModelFinishReason.TOOL_CALLS) == toolCalls.isEmpty()) {
            throw new IllegalArgumentException(
                    "finishReason TOOL_CALLS requires tool calls and vice versa: " + finishReason);
        }
    }

    /** 툴 호출 요청 부재 = 최종 응답. */
    public boolean isFinalAnswer() {
        return toolCalls.isEmpty();
    }

    /** 출력 토큰 한도 도달로 잘린 최종 응답 (finish_reason LENGTH). */
    public boolean isOutputLimitReached() {
        return finishReason == ModelFinishReason.LENGTH;
    }
}
