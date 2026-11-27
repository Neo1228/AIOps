package aiops.target.orchestrator.run.domain;

/**
 * 토큰 사용량 (입력·출력). 0 이상.
 *
 * @param inputTokens 입력 토큰 수
 * @param outputTokens 출력 토큰 수
 */
public record TokenUsage(long inputTokens, long outputTokens) {

    public static final TokenUsage ZERO = new TokenUsage(0, 0);

    public TokenUsage {
        if (inputTokens < 0 || outputTokens < 0) {
            throw new IllegalArgumentException("token counts must be >= 0: " + inputTokens + ", " + outputTokens);
        }
    }

    public TokenUsage plus(TokenUsage other) {
        return new TokenUsage(
                Math.addExact(inputTokens, other.inputTokens), Math.addExact(outputTokens, other.outputTokens));
    }

    /** 입력 + 출력. */
    public long totalTokens() {
        return Math.addExact(inputTokens, outputTokens);
    }
}
