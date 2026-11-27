package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.ModelCompletion;
import aiops.target.orchestrator.run.domain.ModelFinishReason;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolCall;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Function;

/** 테스트 대역 모델 클라이언트: 순서대로 정해진 응답(또는 예외) 반환, 요청 기록. 응답 소진 시 IllegalStateException. */
public final class RecordingModelClient implements ModelClient {

    /** 호출 기록. */
    public record Invocation(ModelPrompt prompt, String idempotencyKey, Duration timeout) {}

    public final List<Invocation> invocations = new CopyOnWriteArrayList<>();
    private final Deque<Function<ModelPrompt, ModelCompletion>> script = new ArrayDeque<>();

    public static ModelCompletion finalAnswer(String content, TokenUsage usage) {
        return new ModelCompletion(
                UUID.randomUUID(), "aiops-chat-small", ModelFinishReason.STOP, content, List.of(), usage);
    }

    /** 출력 토큰 한도 도달로 잘린 최종 응답 (finish_reason LENGTH). */
    public static ModelCompletion truncatedAnswer(String content, TokenUsage usage) {
        return new ModelCompletion(
                UUID.randomUUID(), "aiops-chat-small", ModelFinishReason.LENGTH, content, List.of(), usage);
    }

    public static ModelCompletion toolCalls(TokenUsage usage, ToolCall... toolCalls) {
        return new ModelCompletion(
                UUID.randomUUID(), "aiops-chat-small", ModelFinishReason.TOOL_CALLS, null, List.of(toolCalls), usage);
    }

    public synchronized RecordingModelClient respond(ModelCompletion completion) {
        script.add(prompt -> completion);
        return this;
    }

    public synchronized RecordingModelClient fail(RuntimeException failure) {
        script.add(prompt -> {
            throw failure;
        });
        return this;
    }

    /** 응답 직전 부수 동작(동시 취소, 시계 이동) 후 응답. */
    public synchronized RecordingModelClient respondAfter(Runnable action, ModelCompletion completion) {
        script.add(prompt -> {
            action.run();
            return completion;
        });
        return this;
    }

    /** 이후 모든 호출에 같은 응답 (스크립트 소진 대신). */
    public synchronized RecordingModelClient respondAlways(ModelCompletion completion) {
        script.add(new Function<>() {
            @Override
            public ModelCompletion apply(ModelPrompt prompt) {
                synchronized (RecordingModelClient.this) {
                    script.addFirst(this);
                }
                return completion;
            }
        });
        return this;
    }

    @Override
    public ModelCompletion invokeModel(
            ModelPrompt prompt, String idempotencyKey, PropagationContext context, Duration timeout) {
        invocations.add(new Invocation(prompt, idempotencyKey, timeout));
        Function<ModelPrompt, ModelCompletion> next;
        synchronized (this) {
            next = script.poll();
        }
        if (next == null) {
            throw new IllegalStateException("no scripted model response left");
        }
        return next.apply(prompt);
    }
}
