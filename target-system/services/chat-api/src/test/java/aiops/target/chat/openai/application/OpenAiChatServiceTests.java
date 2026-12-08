package aiops.target.chat.openai.application;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.AgentOrchestrator;
import aiops.target.chat.conversation.domain.AgentReply;
import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.AgentRunRequest;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.WorkspaceId;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

class OpenAiChatServiceTests {

    @Test
    void mapsMessagesToAgentRunAndReturnsOpenAiShape() {
        AtomicReference<AgentRunRequest> captured = new AtomicReference<>();
        AgentOrchestrator orchestrator = request -> {
            captured.set(request);
            return AgentReply.completed(new AgentRunId(UUID.randomUUID()), "hello from agent");
        };
        WorkspaceId workspace = new WorkspaceId(UUID.randomUUID());
        AgentId agent = new AgentId(UUID.randomUUID());
        OpenAiChatService service = new OpenAiChatService(orchestrator, workspace, agent, List.of("aiops-chat-small"));

        OpenAiChatService.ChatCompletionResult response = service.complete(
                "aiops-chat-small",
                List.of(
                        new InputMessage(MessageRole.USER, "hi"),
                        new InputMessage(MessageRole.ASSISTANT, "hello"),
                        new InputMessage(MessageRole.USER, "again")));

        assertThat(response.model()).isEqualTo("aiops-chat-small");
        assertThat(response.content()).isEqualTo("hello from agent");
        assertThat(response.runId()).isNotBlank();
        assertThat(captured.get().workspaceId()).isEqualTo(workspace);
        assertThat(captured.get().agentId()).isEqualTo(agent);
        assertThat(captured.get().inputMessages())
                .extracting(InputMessage::content)
                .containsExactly("hi", "hello", "again");
    }
}
