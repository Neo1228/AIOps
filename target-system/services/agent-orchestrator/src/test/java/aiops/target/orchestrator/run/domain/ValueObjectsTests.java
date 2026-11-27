package aiops.target.orchestrator.run.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.shared.kernel.IdempotencyKey;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class ValueObjectsTests {

    @Test
    void idempotencyKeyRequiresOneTo128NonBlankChars() {
        assertThat(new IdempotencyKey("k".repeat(128)).value()).hasSize(128);
        assertThatThrownBy(() -> new IdempotencyKey("k".repeat(129))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new IdempotencyKey(" ")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void errorDetailRequiresUpperSnakeCode() {
        assertThat(new ErrorDetail("QUOTA_EXCEEDED", "workspace quota exceeded").code())
                .isEqualTo("QUOTA_EXCEEDED");
        assertThatThrownBy(() -> new ErrorDetail("quota", "x")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new ErrorDetail("A".repeat(64), "x")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void tokenUsageAddsAndRejectsNegativeCounts() {
        TokenUsage sum = new TokenUsage(10, 2).plus(new TokenUsage(5, 3));

        assertThat(sum).isEqualTo(new TokenUsage(15, 5));
        assertThat(sum.totalTokens()).isEqualTo(20);
        assertThatThrownBy(() -> new TokenUsage(-1, 0)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void fingerprintDependsOnEveryRequestField() {
        WorkspaceId workspace = new WorkspaceId(UUID.randomUUID());
        AgentId agent = new AgentId(UUID.randomUUID());
        ConversationId conversation = new ConversationId(UUID.randomUUID());
        MessageId message = new MessageId(UUID.randomUUID());
        AgentRunRequest base = new AgentRunRequest(
                workspace, agent, conversation, message, List.of(new InputMessage(MessageRole.USER, "ab")));
        AgentRunRequest same = new AgentRunRequest(
                workspace, agent, conversation, message, List.of(new InputMessage(MessageRole.USER, "ab")));
        AgentRunRequest otherContent = new AgentRunRequest(
                workspace, agent, conversation, message, List.of(new InputMessage(MessageRole.USER, "ac")));
        AgentRunRequest otherRole = new AgentRunRequest(
                workspace, agent, conversation, message, List.of(new InputMessage(MessageRole.ASSISTANT, "ab")));
        AgentRunRequest split = new AgentRunRequest(
                workspace,
                agent,
                conversation,
                message,
                List.of(new InputMessage(MessageRole.USER, "a"), new InputMessage(MessageRole.USER, "b")));

        assertThat(base.fingerprint()).isEqualTo(same.fingerprint()).hasSize(64);
        assertThat(List.of(otherContent.fingerprint(), otherRole.fingerprint(), split.fingerprint()))
                .doesNotContain(base.fingerprint());
    }

    @Test
    void requestRequiresInputMessages() {
        assertThatThrownBy(() -> new AgentRunRequest(
                        new WorkspaceId(UUID.randomUUID()),
                        new AgentId(UUID.randomUUID()),
                        new ConversationId(UUID.randomUUID()),
                        new MessageId(UUID.randomUUID()),
                        List.of()))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void downstreamFailureMapsToUpstreamErrorCodes() {
        DownstreamFailedException timedOut = new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.TIMED_OUT, "upstream request timed out");
        DownstreamFailedException noResponse = new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.NO_RESPONSE, "upstream connection closed without response");

        assertThat(timedOut.toErrorDetail())
                .isEqualTo(new ErrorDetail("UPSTREAM_TIMEOUT", "upstream request timed out"));
        assertThat(noResponse.toErrorDetail().code()).isEqualTo("UPSTREAM_UNAVAILABLE");
        assertThat(DownstreamFailure.TIMED_OUT.isOutcomeUnknown()).isTrue();
        assertThat(DownstreamFailure.NO_RESPONSE.isOutcomeUnknown()).isTrue();
        assertThat(DownstreamFailure.CONNECTION_FAILED.isOutcomeUnknown()).isFalse();
        assertThat(DownstreamFailure.ERROR_RESPONSE.isOutcomeUnknown()).isFalse();
    }
}
