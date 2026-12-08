package aiops.target.orchestrator.summary.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.ModelMessageRole;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.run.infrastructure.RecordingModelClient;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class SummarizeConversationTests {

    private final RecordingModelClient models = new RecordingModelClient();
    private final RecordingQuotaClient quotas = new RecordingQuotaClient();
    private final SummarizeConversation summaries = new SummarizeConversation(
            models,
            quotas,
            Clock.fixed(Instant.parse("2026-12-08T10:00:00Z"), ZoneOffset.UTC),
            "aiops-chat-small",
            512,
            Duration.ofSeconds(20));

    @Test
    void reservesQuotaCallsModelAndCapturesUsage() {
        models.respond(RecordingModelClient.finalAnswer("summary text", new TokenUsage(100, 20)));
        WorkspaceId workspace = new WorkspaceId(UUID.randomUUID());

        SummarizeConversation.Summary summary = summaries.summarize(
                workspace,
                List.of(new InputMessage(MessageRole.USER, "질문"), new InputMessage(MessageRole.ASSISTANT, "답변")),
                "key-1",
                new PropagationContext(Optional.empty(), workspace));

        assertThat(summary.content()).isEqualTo("summary text");
        assertThat(quotas.reservations).hasSize(1);
        assertThat(quotas.captured).containsValue(new TokenUsage(100, 20));
        assertThat(models.invocations.getFirst().prompt().messages().getFirst().role())
                .isEqualTo(ModelMessageRole.SYSTEM);
        assertThat(models.invocations.getFirst().prompt().tools()).isEmpty();
    }

    @Test
    void releasesQuotaWhenModelFails() {
        models.fail(new IllegalStateException("boom"));
        WorkspaceId workspace = new WorkspaceId(UUID.randomUUID());

        assertThatThrownBy(() -> summaries.summarize(
                        workspace,
                        List.of(new InputMessage(MessageRole.USER, "질문")),
                        "key-2",
                        new PropagationContext(Optional.empty(), workspace)))
                .isInstanceOf(IllegalStateException.class);
        assertThat(quotas.released).hasSize(1);
    }
}
