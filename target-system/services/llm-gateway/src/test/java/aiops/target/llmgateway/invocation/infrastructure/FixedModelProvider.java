package aiops.target.llmgateway.invocation.infrastructure;

import aiops.target.llmgateway.invocation.domain.FinishReason;
import aiops.target.llmgateway.invocation.domain.ModelCompletion;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ModelProvider;
import aiops.target.llmgateway.invocation.domain.TokenUsage;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CopyOnWriteArrayList;

/** 테스트 대역: 정해진 응답 반환 또는 정해진 예외 발생. 호출 기록 보관. */
public final class FixedModelProvider implements ModelProvider {

    /** 호출 하나의 기록. */
    public record Call(ModelPrompt prompt, Optional<Traceparent> traceparent) {}

    public static final ModelCompletion DEFAULT_COMPLETION =
            new ModelCompletion("qwen2.5:1.5b", FinishReason.STOP, "4", List.of(), new TokenUsage(12, 3));

    private final List<Call> calls = new CopyOnWriteArrayList<>();
    private volatile ModelCompletion completion = DEFAULT_COMPLETION;
    private volatile RuntimeException failure;

    public void respondWith(ModelCompletion completion) {
        this.completion = completion;
        this.failure = null;
    }

    public void failWith(RuntimeException failure) {
        this.failure = failure;
    }

    public List<Call> calls() {
        return List.copyOf(calls);
    }

    @Override
    public ModelCompletion complete(ModelPrompt prompt, Optional<Traceparent> traceparent) {
        calls.add(new Call(prompt, traceparent));
        RuntimeException current = failure;
        if (current != null) {
            throw current;
        }
        return completion;
    }
}
