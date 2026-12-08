package aiops.target.orchestrator.run.application.tool;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;

class ToolPolicyChainTests {

    private static final ToolCall CALL = new ToolCall("call_1", "calculator", Map.of("expression", "1+1"));

    @Test
    void higherOrderPolicyRunsFirst() {
        ToolPolicyChain chain = new ToolPolicyChain(List.of(policy(1, "LOW"), policy(10, "HIGH")));

        assertThat(chain.check(CALL, "1+1").map(ErrorDetail::code)).contains("HIGH");
    }

    @Test
    void returnsEmptyWhenNoPolicyViolates() {
        ToolPolicyChain chain = new ToolPolicyChain(List.of(policy(1, null)));

        assertThat(chain.check(CALL, "1+1")).isEmpty();
    }

    private static ToolCallPolicy policy(int order, String code) {
        return new ToolCallPolicy() {
            @Override
            public Optional<ErrorDetail> violation(ToolCall call, String userInput) {
                return code == null ? Optional.empty() : Optional.of(new ErrorDetail(code, "test"));
            }

            @Override
            public int order() {
                return order;
            }
        };
    }
}
