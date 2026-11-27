package aiops.target.llmgateway.invocation.domain;

import java.util.List;
import java.util.Objects;

/**
 * 제공자의 모델 응답.
 *
 * @param responseModel 제공자가 반환한 응답 모델 이름
 * @param finishReason 종료 이유
 * @param content 응답 본문. finishReason=TOOL_CALLS이면 null
 * @param toolCalls 툴 호출 요청. 없으면 빈 목록
 * @param usage 토큰 사용량
 */
public record ModelCompletion(
        String responseModel, FinishReason finishReason, String content, List<ToolCall> toolCalls, TokenUsage usage) {

    public ModelCompletion {
        Objects.requireNonNull(responseModel, "responseModel must not be null");
        Objects.requireNonNull(finishReason, "finishReason must not be null");
        Objects.requireNonNull(usage, "usage must not be null");
        toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
    }
}
