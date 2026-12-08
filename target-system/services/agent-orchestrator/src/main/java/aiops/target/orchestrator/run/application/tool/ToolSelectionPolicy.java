package aiops.target.orchestrator.run.application.tool;

import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.Optional;

/** 입력과 무관한 도구 선택을 거부한다. 계산기·현재 시각 도구는 해당 의도가 명시될 때만 허용. */
public final class ToolSelectionPolicy implements ToolCallPolicy {

    @Override
    public Optional<ErrorDetail> violation(ToolCall call, String userInput) {
        if ("calculator".equals(call.toolName())
                && !ToolUseHeuristics.requiresCalculator(userInput)
                && !mentionsCalculator(userInput)) {
            return Optional.of(
                    new ErrorDetail(ErrorDetail.TOOL_SELECTION_REJECTED, "calculator is only for arithmetic input"));
        }
        if ("current_time".equals(call.toolName())
                && !ToolUseHeuristics.requiresCurrentTime(userInput)
                && !userInput.contains("current_time")) {
            return Optional.of(new ErrorDetail(
                    ErrorDetail.TOOL_SELECTION_REJECTED, "current_time is only for current time input"));
        }
        return Optional.empty();
    }

    private static boolean mentionsCalculator(String input) {
        return input.contains("계산기") || input.toLowerCase().contains("calculator");
    }
}
