package aiops.target.orchestrator.run.api;

import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepKind;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** 계약 {@code AgentRun}. 값 없는 선택 필드는 null로 표기. */
public record AgentRunResponse(
        @JsonProperty("run_id") UUID runId,
        @JsonProperty("workspace_id") UUID workspaceId,
        @JsonProperty("agent_id") UUID agentId,
        @JsonProperty("conversation_id") UUID conversationId,
        @JsonProperty("message_id") UUID messageId,
        @JsonProperty("status") AgentRunStatus status,
        @JsonProperty("incomplete_reason") AgentRunIncompleteReason incompleteReason,
        @JsonProperty("error") Error error,
        @JsonProperty("reservation_id") UUID reservationId,
        @JsonProperty("output") Output output,
        @JsonProperty("usage") Usage usage,
        @JsonProperty("steps") List<Step> steps,
        @JsonProperty("created_at") Instant createdAt,
        @JsonProperty("completed_at") Instant completedAt) {

    static AgentRunResponse from(AgentRun run) {
        TokenUsage usage = run.usage();
        return new AgentRunResponse(
                run.id().value(),
                run.workspaceId().value(),
                run.agentId().value(),
                run.conversationId().value(),
                run.messageId().value(),
                run.status(),
                run.incompleteReason().orElse(null),
                run.error().map(Error::from).orElse(null),
                run.reservationId().map(ReservationId::value).orElse(null),
                run.output().map(Output::new).orElse(null),
                new Usage(usage.inputTokens(), usage.outputTokens()),
                run.steps().stream().map(Step::from).toList(),
                run.createdAt(),
                run.completedAt().orElse(null));
    }

    /** 계약 {@code ErrorDetail}. */
    public record Error(
            @JsonProperty("code") String code,
            @JsonProperty("message") String message) {

        static Error from(ErrorDetail error) {
            return new Error(error.code(), error.message());
        }
    }

    /** 계약 {@code AgentRunOutput}. */
    public record Output(@JsonProperty("content") String content) {}

    /** 계약 {@code TokenUsage}. */
    public record Usage(
            @JsonProperty("input_tokens") long inputTokens,
            @JsonProperty("output_tokens") long outputTokens) {}

    /** 계약 {@code AgentStep}. */
    public record Step(
            @JsonProperty("step_id") UUID stepId,
            @JsonProperty("sequence") int sequence,
            @JsonProperty("kind") AgentStepKind kind,
            @JsonProperty("status") AgentStepStatus status,
            @JsonProperty("model") String model,
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("invocation_id") UUID invocationId,
            @JsonProperty("error") Error error,
            @JsonProperty("started_at") Instant startedAt,
            @JsonProperty("completed_at") Instant completedAt) {

        static Step from(AgentStep step) {
            return new Step(
                    step.id().value(),
                    step.sequence(),
                    step.kind(),
                    step.status(),
                    step.model().orElse(null),
                    step.toolName().orElse(null),
                    step.invocationId().orElse(null),
                    step.error().map(Error::from).orElse(null),
                    step.startedAt(),
                    step.completedAt().orElse(null));
        }
    }
}
