package aiops.target.orchestrator.run.application.tool;

import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.Optional;

/**
 * 산술 입력에서 calculator 외 도구 호출을 거부한다 (EXP-0042).
 *
 * <p>정책 개념은 AgentScope Java ToolCallInterceptor의 파라미터 수준 거부 사례를 따른다.
 */
public final class ArithmeticToolPolicy implements ToolCallPolicy {

    @Override
    public Optional<ErrorDetail> violation(ToolCall call, String userInput) {
        if (!"calculator".equals(call.toolName()) && ToolUseHeuristics.requiresCalculator(userInput)) {
            return Optional.of(
                    new ErrorDetail(ErrorDetail.TOOL_SELECTION_REJECTED, "use calculator for arithmetic input"));
        }
        return Optional.empty();
    }
}
