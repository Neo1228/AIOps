package aiops.target.llmgateway.invocation.application;

import aiops.target.llmgateway.invocation.domain.IdempotencyKey;
import aiops.target.llmgateway.invocation.domain.InvocationStatus;
import aiops.target.llmgateway.invocation.domain.ModelCompletion;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import aiops.target.llmgateway.invocation.domain.ModelInvocationId;
import aiops.target.llmgateway.invocation.domain.ModelNotFoundException;
import aiops.target.llmgateway.invocation.domain.ModelProvider;
import aiops.target.llmgateway.invocation.domain.ModelProviderFailedException;
import aiops.target.llmgateway.invocation.domain.ModelUsageEventPublisher;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.ProviderFailure;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * 모델 호출 유스케이스: 멱등 판정 → 제공자 호출(재시도 없음) → ModelUsageRecorded 발행 → 결과 반환.
 *
 * <p>이벤트 발행은 응답 확정 후 같은 요청 스레드에서 실행. 발행 실패는 포트 구현의 로그·지표로 기록, 응답 실패로 미전파.
 */
public class ModelInvocationService {

    private static final Logger log = LoggerFactory.getLogger(ModelInvocationService.class);

    private final ModelProvider provider;
    private final ModelUsageEventPublisher publisher;
    private final IdempotencyRecords idempotencyRecords;
    private final Clock clock;

    public ModelInvocationService(
            ModelProvider provider,
            ModelUsageEventPublisher publisher,
            IdempotencyRecords idempotencyRecords,
            Clock clock) {
        this.provider = Objects.requireNonNull(provider, "provider must not be null");
        this.publisher = Objects.requireNonNull(publisher, "publisher must not be null");
        this.idempotencyRecords = Objects.requireNonNull(idempotencyRecords, "idempotencyRecords must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    /** 같은 멱등 키·같은 본문 재요청은 제공자 재호출·이벤트 재발행 없이 첫 결과 반환. */
    public ModelInvocation invokeModel(
            IdempotencyKey idempotencyKey, InvokeModelCommand command, Optional<Traceparent> traceparent) {
        return idempotencyRecords.execute(idempotencyKey, command, () -> invokeOnce(command, traceparent));
    }

    private ModelInvocation invokeOnce(InvokeModelCommand command, Optional<Traceparent> traceparent) {
        Instant startedAt = clock.instant();
        ModelCompletion completion;
        try {
            completion = provider.complete(command.prompt(), traceparent);
        } catch (ModelProviderFailedException e) {
            logFailure(command, statusOf(e.failure()), e.failure().name(), startedAt);
            throw e;
        } catch (ModelNotFoundException e) {
            logFailure(command, InvocationStatus.FAILED, "MODEL_NOT_FOUND", startedAt);
            throw e;
        }
        ModelInvocation invocation = new ModelInvocation(
                new ModelInvocationId(UUID.randomUUID()),
                command.runId(),
                command.prompt().model(),
                completion,
                startedAt,
                clock.instant());
        publisher.publish(
                ModelUsageRecorded.of(UUID.randomUUID(), invocation, command.reservationId(), command.workspaceId()),
                traceparent);
        log.atInfo()
                .setMessage("model invocation completed: input_tokens={} output_tokens={}")
                .addArgument(completion.usage().inputTokens())
                .addArgument(completion.usage().outputTokens())
                .addKeyValue("event", "model_invocation_completed")
                .addKeyValue("invocation_id", invocation.id())
                .addKeyValue("run_id", command.runId())
                .addKeyValue("workspace_id", command.workspaceId())
                .addKeyValue("gen_ai.request.model", invocation.requestModel())
                .addKeyValue("gen_ai.response.model", completion.responseModel())
                .addKeyValue("finish_reason", completion.finishReason())
                .addKeyValue("input_tokens", completion.usage().inputTokens())
                .addKeyValue("output_tokens", completion.usage().outputTokens())
                .addKeyValue(
                        "duration_ms",
                        Duration.between(startedAt, invocation.completedAt()).toMillis())
                .log();
        return invocation;
    }

    private static InvocationStatus statusOf(ProviderFailure failure) {
        return failure == ProviderFailure.TIMED_OUT ? InvocationStatus.TIMED_OUT : InvocationStatus.FAILED;
    }

    private void logFailure(InvokeModelCommand command, InvocationStatus status, String failure, Instant startedAt) {
        log.atWarn()
                .setMessage("model invocation failed: status={} failure={}")
                .addArgument(status)
                .addArgument(failure)
                .addKeyValue("event", "model_invocation_failed")
                .addKeyValue("status", status)
                .addKeyValue("failure", failure)
                .addKeyValue("run_id", command.runId())
                .addKeyValue("workspace_id", command.workspaceId())
                .addKeyValue("gen_ai.request.model", command.prompt().model())
                .addKeyValue(
                        "duration_ms",
                        Duration.between(startedAt, clock.instant()).toMillis())
                .log();
    }
}
