package aiops.target.chat.openai.application;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.AgentOrchestrator;
import aiops.target.chat.conversation.domain.AgentReply;
import aiops.target.chat.conversation.domain.AgentRunRequest;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.WorkspaceId;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.UUID;

/** OpenAI Chat Completions 요청을 Agent Run으로 변환한다. 시스템 메시지는 대상 에이전트 시스템 프롬프트로 대체한다. */
public final class OpenAiChatService {

    private final AgentOrchestrator orchestrator;
    private final WorkspaceId workspaceId;
    private final AgentId agentId;
    private final List<String> models;

    public OpenAiChatService(
            AgentOrchestrator orchestrator, WorkspaceId workspaceId, AgentId agentId, List<String> models) {
        this.orchestrator = Objects.requireNonNull(orchestrator, "orchestrator must not be null");
        this.workspaceId = Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        this.agentId = Objects.requireNonNull(agentId, "agentId must not be null");
        this.models = List.copyOf(models);
    }

    public record ChatCompletionResult(
            String runId, String model, String content, int promptTokens, int completionTokens) {}

    public List<String> models() {
        return models;
    }

    public ChatCompletionResult complete(String model, List<InputMessage> requested) {
        List<InputMessage> messages = new ArrayList<>(requested);
        if (messages.isEmpty() || messages.getLast().role() != MessageRole.USER) {
            throw new IllegalArgumentException("last message must be user");
        }
        AgentReply reply = orchestrator.createAgentRun(new AgentRunRequest(
                workspaceId,
                agentId,
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                messages));
        if (reply.error() != null) {
            throw new IllegalStateException(reply.error().message());
        }
        int promptTokens = Math.max(
                1, requested.stream().mapToInt(m -> m.content().length()).sum() / 4);
        int completionTokens = Math.max(1, reply.content().length() / 4);
        return new ChatCompletionResult(
                reply.runId().toString(), model, reply.content(), promptTokens, completionTokens);
    }
}
