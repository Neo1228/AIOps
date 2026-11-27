package aiops.target.llmgateway.invocation.domain;

/** 모델 호출 1건의 토큰 사용량. 제공자 응답 {@code usage} 기준, 각 값 0 이상. */
public record TokenUsage(long inputTokens, long outputTokens) {

    public TokenUsage {
        if (inputTokens < 0 || outputTokens < 0) {
            throw new IllegalArgumentException("token counts must be >= 0");
        }
    }
}
