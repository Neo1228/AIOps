package aiops.target.chat.conversation.infrastructure;

import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.completed;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.completedWhen;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.endedWithoutOutput;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.problem;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.AgentReply;
import aiops.target.chat.conversation.domain.AgentRunRejectedException;
import aiops.target.chat.conversation.domain.AgentRunRejection;
import aiops.target.chat.conversation.domain.AgentRunRequest;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.DownstreamFailure;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.WorkspaceId;
import java.io.IOException;
import java.net.ServerSocket;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;

/** 실제 HTTP 왕복 검증: 프로세스 내 HTTP 서버가 agent-orchestrator 역할. */
class HttpAgentOrchestratorTests {

    private static final Duration READ_TIMEOUT = Duration.ofMillis(300);

    private final RecordingAgentOrchestratorServer server = new RecordingAgentOrchestratorServer();
    private final HttpAgentOrchestrator orchestrator =
            new HttpAgentOrchestrator(server.baseUrl(), Duration.ofSeconds(1), READ_TIMEOUT);
    private final AgentRunRequest request = new AgentRunRequest(
            WorkspaceId.newId(),
            AgentId.newId(),
            ConversationId.newId(),
            MessageId.newId(),
            List.of(
                    new InputMessage(MessageRole.USER, "q1"),
                    new InputMessage(MessageRole.ASSISTANT, "a1"),
                    new InputMessage(MessageRole.USER, "q2")));

    @AfterEach
    void stop() {
        server.close();
    }

    @Test
    void sendsContractRequestWithMessageIdAsIdempotencyKey() {
        server.respond(completed("hello"));

        AgentReply reply = orchestrator.createAgentRun(request);

        assertThat(reply.content()).isEqualTo("hello");
        RecordingAgentOrchestratorServer.Received received = server.received().getFirst();
        assertThat(received.idempotencyKey()).isEqualTo(request.messageId().toString());
        assertThat(received.baggage()).isEqualTo("workspace_id=" + request.workspaceId());
        JsonNode body = received.body();
        assertThat(body.propertyNames())
                .containsExactlyInAnyOrder(
                        "workspace_id", "agent_id", "conversation_id", "message_id", "input_messages");
        assertThat(body.path("message_id").asString())
                .isEqualTo(request.messageId().toString());
        assertThat(body.path("input_messages").get(2).path("role").asString()).isEqualTo("USER");
        assertThat(body.path("input_messages").get(2).path("content").asString())
                .isEqualTo("q2");
    }

    @Test
    void incompleteRunStillRepliesWithOutput() {
        server.respond(
                r -> new RecordingAgentOrchestratorServer.Reply(201, "application/json", """
                {"run_id": "6f1c1f8e-7d43-4a8a-9f1e-1b2c3d4e5f60", "status": "INCOMPLETE",
                 "output": {"content": "partial"}}
                """, new CountDownLatch(0)));

        assertThat(orchestrator.createAgentRun(request).content()).isEqualTo("partial");
    }

    @Test
    void stepLimitedRunWithOutputIsAnswerWithNotice() {
        server.respond(
                r -> new RecordingAgentOrchestratorServer.Reply(201, "application/json", """
                {"run_id": "6f1c1f8e-7d43-4a8a-9f1e-1b2c3d4e5f60", "status": "INCOMPLETE",
                 "incomplete_reason": "MAX_STEPS_EXCEEDED",
                 "output": {"content": "PostgreSQL 연결 수는 12개입니다."}}
                """, new CountDownLatch(0)));

        var reply = orchestrator.createAgentRun(request);

        assertThat(reply.error()).isNull();
        assertThat(reply.content())
                .startsWith("PostgreSQL 연결 수는 12개입니다.")
                .endsWith("※ 단계 한도로 일부 항목은 조회하지 못했습니다. 남은 항목은 다시 요청해 주세요.");
    }

    @Test
    void outputLimitRunKeepsTruncatedOutputWithTruncationNotice() {
        server.respond(
                r -> new RecordingAgentOrchestratorServer.Reply(201, "application/json", """
                {"run_id": "6f1c1f8e-7d43-4a8a-9f1e-1b2c3d4e5f60", "status": "INCOMPLETE",
                 "incomplete_reason": "OUTPUT_LIMIT_REACHED",
                 "output": {"content": "truncated"}}
                """, new CountDownLatch(0)));

        var reply = orchestrator.createAgentRun(request);

        assertThat(reply.error()).isNull();
        assertThat(reply.content()).startsWith("truncated").endsWith("※ 응답이 길이 한도로 잘렸습니다. 이어서 요청하면 나머지를 답변합니다.");
    }

    @Test
    void incompleteRunWithoutOutputReturnsErrorReply() {
        server.respond(
                r -> new RecordingAgentOrchestratorServer.Reply(201, "application/json", """
                {"run_id": "6f1c1f8e-7d43-4a8a-9f1e-1b2c3d4e5f60", "status": "INCOMPLETE",
                 "incomplete_reason": "MAX_STEPS_EXCEEDED",
                 "output": null}
                """, new CountDownLatch(0)));

        var reply = orchestrator.createAgentRun(request);

        assertThat(reply.content()).isEmpty();
        assertThat(reply.error()).isNotNull();
        assertThat(reply.error().code().name()).isEqualTo("AGENT_RUN_INCOMPLETE");
        assertThat(reply.error().message()).contains("split the request");
    }

    @Test
    void quotaRejectionIsPassedThroughWithRunId() {
        server.respond(problem(429, "QUOTA_EXCEEDED"));

        assertThatThrownBy(() -> orchestrator.createAgentRun(request))
                .isInstanceOfSatisfying(AgentRunRejectedException.class, e -> {
                    assertThat(e.rejection()).isEqualTo(AgentRunRejection.QUOTA_EXCEEDED);
                    assertThat(e.runId()).isPresent();
                    assertThat(e.getMessage()).isEqualTo("workspace quota exceeded");
                });
    }

    @Test
    void notFoundRejectionsArePassedThrough() {
        server.respond(problem(404, "AGENT_NOT_FOUND"));
        assertThatThrownBy(() -> orchestrator.createAgentRun(request))
                .isInstanceOfSatisfying(
                        AgentRunRejectedException.class,
                        e -> assertThat(e.rejection()).isEqualTo(AgentRunRejection.AGENT_NOT_FOUND));

        server.respond(problem(404, "WORKSPACE_NOT_FOUND"));
        assertThatThrownBy(() -> orchestrator.createAgentRun(request))
                .isInstanceOfSatisfying(
                        AgentRunRejectedException.class,
                        e -> assertThat(e.rejection()).isEqualTo(AgentRunRejection.WORKSPACE_NOT_FOUND));
    }

    @Test
    void slowResponseTimesOut() {
        // 게이트를 열지 않음: 응답 없이 read timeout 경로만 시험
        server.respond(completedWhen(new CountDownLatch(1)));

        assertFailure(DownstreamFailure.TIMED_OUT, "upstream request timed out");
    }

    @Test
    void upstreamStatusesMapToFailureKinds() {
        server.respond(problem(504, "UPSTREAM_TIMEOUT"));
        assertFailure(DownstreamFailure.TIMED_OUT, "upstream request timed out");

        server.respond(problem(502, "UPSTREAM_UNAVAILABLE"));
        assertFailure(DownstreamFailure.ERROR_RESPONSE, "upstream responded with status 502");

        server.respond(problem(503, "UPSTREAM_UNAVAILABLE"));
        assertFailure(DownstreamFailure.UNAVAILABLE, "upstream responded with status 503");

        server.respond(problem(500, "INTERNAL_ERROR"));
        assertFailure(DownstreamFailure.ERROR_RESPONSE, "upstream responded with status 500");

        server.respond(problem(422, "IDEMPOTENCY_KEY_REUSED"));
        assertFailure(DownstreamFailure.ERROR_RESPONSE, "upstream responded with status 422");
    }

    @Test
    void runEndedWithoutOutputIsErrorResponse() {
        server.respond(endedWithoutOutput("CANCELLED"));

        assertFailure(DownstreamFailure.ERROR_RESPONSE, "upstream run ended with status CANCELLED");
    }

    @Test
    void unreadableBodyIsErrorResponse() {
        server.respond(
                r -> new RecordingAgentOrchestratorServer.Reply(201, "text/plain", "oops", new CountDownLatch(0)));

        assertFailure(DownstreamFailure.ERROR_RESPONSE, "upstream returned unreadable response body");
    }

    @Test
    void refusedConnectionIsUnavailable() throws IOException {
        int closedPort;
        try (ServerSocket socket = new ServerSocket(0)) {
            closedPort = socket.getLocalPort();
        }
        HttpAgentOrchestrator unreachable = new HttpAgentOrchestrator(
                URI.create("http://127.0.0.1:" + closedPort), Duration.ofSeconds(1), READ_TIMEOUT);

        assertThatThrownBy(() -> unreachable.createAgentRun(request))
                .isInstanceOfSatisfying(
                        AgentOrchestratorFailedException.class,
                        e -> assertThat(e.failure()).isEqualTo(DownstreamFailure.UNAVAILABLE));
    }

    @Test
    void runIdIsReadOnlyFromAgentRunInstance() {
        assertThat(HttpAgentOrchestrator.runIdOf("/v1/agent-runs/6f1c1f8e-7d43-4a8a-9f1e-1b2c3d4e5f60"))
                .isPresent();
        assertThat(HttpAgentOrchestrator.runIdOf("/v1/agent-runs")).isEmpty();
        assertThat(HttpAgentOrchestrator.runIdOf(null)).isEmpty();
    }

    private void assertFailure(DownstreamFailure failure, String symptom) {
        assertThatThrownBy(() -> orchestrator.createAgentRun(request))
                .isInstanceOfSatisfying(AgentOrchestratorFailedException.class, e -> {
                    assertThat(e.failure()).isEqualTo(failure);
                    assertThat(e.getMessage()).isEqualTo(symptom).doesNotContain("orchestrator");
                });
    }
}
