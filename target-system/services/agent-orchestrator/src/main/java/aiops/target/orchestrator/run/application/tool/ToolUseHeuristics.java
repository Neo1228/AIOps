package aiops.target.orchestrator.run.application.tool;

import java.util.regex.Pattern;

/**
 * 도구 선택 휴리스틱: 산술·시간 질의 패턴.
 *
 * <p>개념 출처: Agno tool hooks / AgentScope tool interceptor의 입력 기반 정책 분리. 계산 패턴은 이 저장소 실험
 * (EXP-0040~0042)에서 도출했다.
 */
public final class ToolUseHeuristics {

    private static final Pattern ARITHMETIC = Pattern.compile(
            "\\d\\s*(?:[+\\-*/×÷]|곱하기|더하기|빼기|나누기|곱|더|빼|나누)\\s*\\d"
                    + "|\\d+\\s*(?:을|를)?\\s*\\d+\\s*(?:으로|로)\\s*(?:나누|곱하|더하|빼)"
                    + "|\\d\\s*(?:times|plus|minus|multiplied\\s+by|divided\\s+by)\\s*\\d",
            Pattern.CASE_INSENSITIVE);
    private static final Pattern DATE_OR_TIME =
            Pattern.compile("\\b\\d{4}-\\d{2}-\\d{2}(?:[T\\s]\\d{2}:\\d{2}(?::\\d{2})?)?\\b|\\b\\d{2}:\\d{2}\\b");
    private static final Pattern TIME_QUERY = Pattern.compile(
            "(현재\\s*시각|지금\\s*(?:시간|몇\\s*시)|오늘\\s*날짜|current\\s+(?:time|date))", Pattern.CASE_INSENSITIVE);

    private ToolUseHeuristics() {}

    public static boolean requiresCalculator(String input) {
        String withoutDates = DATE_OR_TIME.matcher(input).replaceAll(" ");
        return ARITHMETIC.matcher(withoutDates).find();
    }

    public static boolean requiresCurrentTime(String input) {
        return TIME_QUERY.matcher(input).find();
    }
}
