package aiops.target.orchestrator.summary.application;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.ModelCompletion;
import aiops.target.orchestrator.run.domain.ModelMessage;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import java.time.Clock;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

/**
 * 대화 요약 LLM 호출. Run과 분리된 짧은 호출이지만 쿼터 예약·확정·해제 경로를 동일하게 사용한다.
 */
public final class SummarizeConversation {

    private static final String SYSTEM =
            "You summarize conversations for another assistant. Keep decisions, constraints, names, numbers, "
                    + "and unresolved questions. Use the same language as the conversation. Return only the summary.";
    private static final int REQUESTED_TOKENS = 8_000;
    private static final int PROMPT_VERSION = 1;

    private final ModelClient models;
    private final QuotaClient quotas;
    private final Clock clock;
    private final String model;
    private final int maxOutputTokens;
    private final Duration timeout;

    public SummarizeConversation(
            ModelClient models, QuotaClient quotas, Clock clock, String model, int maxOutputTokens, Duration timeout) {
        this.models = Objects.requireNonNull(models, "models must not be null");
        this.quotas = Objects.requireNonNull(quotas, "quotas must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.model = Objects.requireNonNull(model, "model must not be null");
        this.maxOutputTokens = maxOutputTokens;
        this.timeout = timeout;
    }

    public Summary summarize(
            WorkspaceId workspaceId, List<InputMessage> messages, String idempotencyKey, PropagationContext context) {
        AgentRunId runId = AgentRunId.newId();
        ReservationId reservation = quotas.reserveQuota(
                workspaceId, runId, REQUESTED_TOKENS, "summary-" + idempotencyKey, context, timeout);
        try {
            List<ModelMessage> promptMessages = new ArrayList<>();
            promptMessages.add(ModelMessage.system(SYSTEM));
            for (InputMessage message : messages) {
                promptMessages.add(ModelMessage.of(message));
            }
            ModelCompletion completion = models.invokeModel(
                    new ModelPrompt(workspaceId, runId, reservation, model, promptMessages, List.of(), maxOutputTokens),
                    "summary-" + idempotencyKey,
                    context,
                    timeout);
            quotas.captureReservation(reservation, completion.usage(), context);
            String content = completion.content();
            if (content == null || content.isBlank()) {
                throw new IllegalStateException("summary model returned empty content");
            }
            return new Summary(content, completion.model(), completion.usage(), clock.instant(), PROMPT_VERSION);
        } catch (RuntimeException e) {
            quotas.releaseReservation(reservation, context);
            throw e;
        }
    }

    public record Summary(
            String content, String model, TokenUsage usage, java.time.Instant createdAt, int promptVersion) {}
}
