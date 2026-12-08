package aiops.target.orchestrator.run.application.tool;

import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.Comparator;
import java.util.List;
import java.util.Optional;

/**
 * 도구 정책 체인. order 내림차순으로 첫 위반을 반환한다.
 *
 * <p>AgentScope Java 인터셉터 체인의 순서 규약(큰 order가 바깥)을 동기 실행에 맞게 이식했다.
 */
public final class ToolPolicyChain {

    private final List<ToolCallPolicy> policies;

    public ToolPolicyChain(List<ToolCallPolicy> policies) {
        this.policies = policies.stream()
                .sorted(Comparator.comparingInt(ToolCallPolicy::order).reversed())
                .toList();
    }

    public static ToolPolicyChain defaults() {
        return new ToolPolicyChain(List.of(new ArithmeticToolPolicy(), new ToolSelectionPolicy()));
    }

    public Optional<ErrorDetail> check(ToolCall call, String userInput) {
        for (ToolCallPolicy policy : policies) {
            Optional<ErrorDetail> violation = policy.violation(call, userInput);
            if (violation.isPresent()) {
                return violation;
            }
        }
        return Optional.empty();
    }
}
