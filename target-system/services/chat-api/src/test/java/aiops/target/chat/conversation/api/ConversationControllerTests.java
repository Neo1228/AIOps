package aiops.target.chat.conversation.api;

import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.completed;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.completedWhen;
import static aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer.problem;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.matchesPattern;
import static org.hamcrest.Matchers.not;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.chat.config.InMemoryApplicationConfiguration;
import aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer;
import com.jayway.jsonpath.JsonPath;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

@WebMvcTest({ConversationController.class, ConversationAttachmentController.class})
@Import(InMemoryApplicationConfiguration.class)
class ConversationControllerTests {

    private static final String UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

    @Autowired
    MockMvc mockMvc;

    @Autowired
    RecordingAgentOrchestratorServer server;

    String conversationId;

    /** 테스트 간 메모리 저장소 공유 → 대화·멱등 키를 테스트마다 새로 생성. */
    @BeforeEach
    void setUp() throws Exception {
        server.respond(completed("hello back"));
        String body = mockMvc.perform(post("/v1/conversations")
                        .header("Idempotency-Key", "c-" + UUID.randomUUID())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"workspace_id": "%s", "agent_id": "%s", "title": "t"}
                                """.formatted(UUID.randomUUID(), UUID.randomUUID())))
                .andExpect(status().isCreated())
                .andReturn()
                .getResponse()
                .getContentAsString();
        conversationId = JsonPath.read(body, "$.conversation_id");
    }

    private ResultActions send(String key, String body) throws Exception {
        return mockMvc.perform(post("/v1/conversations/{id}/messages", conversationId)
                .header("Idempotency-Key", key)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body));
    }

    private static String messageBody(String text) {
        return "{\"content\": \"" + text + "\"}";
    }

    private void expectProblem(ResultActions result, int status, String code, String category) throws Exception {
        result.andExpect(status().is(status))
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.type").value("about:blank"))
                .andExpect(jsonPath("$.status").value(status))
                .andExpect(jsonPath("$.code").value(code))
                .andExpect(jsonPath("$.category").value(category))
                .andExpect(jsonPath("$.request_id").exists())
                .andExpect(jsonPath("$.detail").value(not(containsString("orchestrator"))));
    }

    @Test
    void listsConversationsForWorkspace() throws Exception {
        UUID workspaceId = UUID.randomUUID();
        UUID agentId = UUID.randomUUID();
        mockMvc.perform(post("/v1/conversations")
                        .header("Idempotency-Key", "list-" + UUID.randomUUID())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"workspace_id": "%s", "agent_id": "%s", "title": "listed"}
                                """.formatted(workspaceId, agentId)))
                .andExpect(status().isCreated());

        mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("limit", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].workspace_id").value(workspaceId.toString()))
                .andExpect(jsonPath("$.items[0].title").value("listed"));
    }

    @Test
    void exportsAndImportsConversation() throws Exception {
        server.respond(completed("exported answer"));
        send("export-1", messageBody("exported question")).andExpect(status().isCreated());
        mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "context.md", "media_type": "text/markdown", "content": "# context"}
                                """))
                .andExpect(status().isCreated());

        String exported = mockMvc.perform(get("/v1/conversations/{id}/export", conversationId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.format").value("aiops.conversation.v1"))
                .andExpect(jsonPath("$.messages.length()").value(2))
                .andExpect(jsonPath("$.attachments.length()").value(1))
                .andExpect(jsonPath("$.attachments[0].filename").value("context.md"))
                .andReturn()
                .getResponse()
                .getContentAsString();
        String workspaceId = JsonPath.read(exported, "$.conversation.workspace_id");
        String agentId = JsonPath.read(exported, "$.conversation.agent_id");
        String throughMessageId = JsonPath.read(exported, "$.messages[1].message_id");

        String forked = mockMvc.perform(post("/v1/conversations/{id}/fork", conversationId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"through_message_id\":\"" + throughMessageId + "\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.title").value(org.hamcrest.Matchers.containsString("(fork)")))
                .andReturn()
                .getResponse()
                .getContentAsString();
        String forkedId = JsonPath.read(forked, "$.conversation_id");
        mockMvc.perform(get("/v1/conversations/{id}/messages", forkedId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2));
        mockMvc.perform(get("/v1/conversations/{id}/attachments", forkedId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].filename").value("context.md"));
        mockMvc.perform(get("/v1/conversations/{id}/lineage", forkedId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.parent.conversation_id").value(conversationId))
                .andExpect(jsonPath("$.parent.through_message_id").isNotEmpty());
        mockMvc.perform(get("/v1/conversations/{id}/lineage", conversationId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.children.length()").value(1))
                .andExpect(jsonPath("$.children[0].conversation_id").value(forkedId));
        mockMvc.perform(get("/v1/conversations/{id}/lineage/tree", forkedId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ancestors.length()").value(1))
                .andExpect(jsonPath("$.descendants.length()").value(0));
        mockMvc.perform(get("/v1/conversations/{id}/lineage/tree", conversationId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.descendants.length()").value(1));

        String imported = mockMvc.perform(post("/v1/conversations/import")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"workspace_id":"%s","agent_id":"%s","title":"imported","messages":[
                                  {"role":"user","content":"imported question"},
                                  {"role":"assistant","content":"imported answer"}],
                                 "attachments":[{"filename":"imported.txt","content":"imported context"}]}
                                """.formatted(workspaceId, agentId)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.title").value("imported"))
                .andReturn()
                .getResponse()
                .getContentAsString();
        String importedId = JsonPath.read(imported, "$.conversation_id");

        mockMvc.perform(get("/v1/conversations/{id}/messages", importedId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[0].content").value("imported question"))
                .andExpect(jsonPath("$.items[1].content").value("imported answer"));
        mockMvc.perform(get("/v1/conversations/{id}/attachments", importedId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].filename").value("imported.txt"));
    }

    @Test
    void paginatesSearchesAndDeletesConversations() throws Exception {
        UUID workspaceId = UUID.randomUUID();
        for (String title : java.util.List.of("alpha", "beta", "gamma")) {
            mockMvc.perform(post("/v1/conversations")
                            .header("Idempotency-Key", "page-" + UUID.randomUUID())
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("""
                                    {"workspace_id": "%s", "agent_id": "%s", "title": "%s"}
                                    """.formatted(workspaceId, UUID.randomUUID(), title)))
                    .andExpect(status().isCreated());
        }

        String first = mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("limit", "2"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.next_page_token").isNotEmpty())
                .andReturn()
                .getResponse()
                .getContentAsString();
        String token = JsonPath.read(first, "$.next_page_token");

        mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("limit", "2")
                        .param("page_token", token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1));

        mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("q", "beta"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].title").value("beta"));

        String listed = mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("q", "alpha"))
                .andReturn()
                .getResponse()
                .getContentAsString();
        String deletedId = JsonPath.read(listed, "$.items[0].conversation_id");
        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete(
                        "/v1/conversations/{id}", deletedId))
                .andExpect(status().isNoContent());
        mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("q", "alpha"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(0));
        mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("q", "alpha")
                        .param("trash", "true"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1));
        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post(
                        "/v1/conversations/{id}/restore", deletedId))
                .andExpect(status().isNoContent());
        mockMvc.perform(get("/v1/conversations")
                        .param("workspace_id", workspaceId.toString())
                        .param("q", "alpha"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1));
    }

    @Test
    void createConversationReturnsCreatedWithLocation() throws Exception {
        mockMvc.perform(post("/v1/conversations")
                        .header("Idempotency-Key", "c-" + UUID.randomUUID())
                        .header("X-Request-Id", "req-1")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"workspace_id": "%s", "agent_id": "%s"}
                                """.formatted(UUID.randomUUID(), UUID.randomUUID())))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", matchesPattern("/v1/conversations/" + UUID_PATTERN)))
                .andExpect(header().string("X-Request-Id", "req-1"))
                .andExpect(jsonPath("$.title").value(org.hamcrest.Matchers.nullValue()))
                .andExpect(jsonPath("$.created_at").value("2026-11-27T10:00:00Z"));
    }

    @Test
    void sendMessageReturnsUserAndCompletedAssistantMessages() throws Exception {
        send("m-1", messageBody("hello"))
                .andExpect(status().isCreated())
                .andExpect(header().string(
                                "Location",
                                matchesPattern("/v1/conversations/" + conversationId + "/messages/" + UUID_PATTERN)))
                .andExpect(jsonPath("$.user_message.role").value("USER"))
                .andExpect(jsonPath("$.user_message.status").value("ACCEPTED"))
                .andExpect(jsonPath("$.user_message.content").value("hello"))
                .andExpect(jsonPath("$.assistant_message.role").value("ASSISTANT"))
                .andExpect(jsonPath("$.assistant_message.status").value("COMPLETED"))
                .andExpect(jsonPath("$.assistant_message.content").value("hello back"))
                .andExpect(jsonPath("$.assistant_message.run_id").value(matchesPattern(UUID_PATTERN)))
                .andExpect(jsonPath("$.assistant_message.error").value(org.hamcrest.Matchers.nullValue()));
    }

    @Test
    void invalidMessagesAreRejectedAsInvalidMessage() throws Exception {
        expectProblem(send("m-1", messageBody("   ")), 400, "INVALID_MESSAGE", "POLICY_REJECTION");
        expectProblem(send("m-2", "{}"), 400, "INVALID_MESSAGE", "POLICY_REJECTION");
        expectProblem(send("m-3", messageBody("a".repeat(8001))), 400, "INVALID_MESSAGE", "POLICY_REJECTION");
        send("m-4", messageBody("a".repeat(8000))).andExpect(status().isCreated());
    }

    @Test
    void malformedRequestsAreInvalidRequest() throws Exception {
        expectProblem(
                mockMvc.perform(post("/v1/conversations/{id}/messages", conversationId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(messageBody("hello"))),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
        expectProblem(send("m-1", "{\"content\": \"hi\", \"extra\": 1}"), 400, "INVALID_REQUEST", "POLICY_REJECTION");
        expectProblem(send("k".repeat(129), messageBody("hi")), 400, "INVALID_REQUEST", "POLICY_REJECTION");
    }

    @Test
    void unknownConversationIsNotFound() throws Exception {
        conversationId = UUID.randomUUID().toString();
        expectProblem(send("m-1", messageBody("hello")), 404, "CONVERSATION_NOT_FOUND", "POLICY_REJECTION");
    }

    @Test
    void downstreamPolicyRejectionsArePassedThrough() throws Exception {
        server.respond(problem(429, "QUOTA_EXCEEDED"));
        expectProblem(send("m-1", messageBody("hello")), 429, "QUOTA_EXCEEDED", "POLICY_REJECTION");

        server.respond(problem(404, "AGENT_NOT_FOUND"));
        expectProblem(send("m-2", messageBody("hello")), 404, "AGENT_NOT_FOUND", "POLICY_REJECTION");
    }

    @Test
    void downstreamSystemFailuresAreTranslated() throws Exception {
        // 게이트를 열지 않음: 응답 없이 read timeout 경로만 시험 (서버 종료 시 대기 중단)
        server.respond(completedWhen(new CountDownLatch(1)));
        expectProblem(send("m-1", messageBody("hello")), 504, "UPSTREAM_TIMEOUT", "SYSTEM_FAILURE");

        server.respond(problem(500, "INTERNAL_ERROR"));
        expectProblem(send("m-2", messageBody("hello")), 502, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");

        server.respond(problem(503, "UPSTREAM_UNAVAILABLE"));
        expectProblem(send("m-3", messageBody("hello")), 503, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");
    }

    @Test
    void idempotentReplaysReturnSameResultOrConflict() throws Exception {
        send("m-1", messageBody("hello")).andExpect(status().isCreated());
        send("m-1", messageBody("hello")).andExpect(status().isCreated());
        expectProblem(send("m-1", messageBody("other")), 422, "IDEMPOTENCY_KEY_REUSED", "POLICY_REJECTION");

        server.respond(problem(429, "QUOTA_EXCEEDED"));
        send("m-2", messageBody("hello")).andExpect(status().isTooManyRequests());
        expectProblem(send("m-2", messageBody("hello")), 429, "QUOTA_EXCEEDED", "POLICY_REJECTION");
    }

    @Test
    void replayOfUnavailableFailureAnswersOriginalServiceUnavailable() throws Exception {
        server.respond(problem(503, "UPSTREAM_UNAVAILABLE"));
        expectProblem(send("m-1", messageBody("hello")), 503, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");

        expectProblem(send("m-1", messageBody("hello")), 503, "UPSTREAM_UNAVAILABLE", "SYSTEM_FAILURE");
    }

    @Test
    void timeoutAnswersGatewayTimeoutAndListsOutcomeUnknownAssistant() throws Exception {
        server.respond(problem(504, "UPSTREAM_TIMEOUT"));
        expectProblem(send("m-1", messageBody("hello")), 504, "UPSTREAM_TIMEOUT", "SYSTEM_FAILURE");
        expectProblem(send("m-1", messageBody("hello")), 504, "UPSTREAM_TIMEOUT", "SYSTEM_FAILURE");

        mockMvc.perform(get("/v1/conversations/{id}/messages", conversationId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[1].role").value("ASSISTANT"))
                .andExpect(jsonPath("$.items[1].status").value("OUTCOME_UNKNOWN"))
                .andExpect(jsonPath("$.items[1].content").value(org.hamcrest.Matchers.nullValue()))
                .andExpect(jsonPath("$.items[1].error.code").value("UPSTREAM_TIMEOUT"))
                .andExpect(jsonPath("$.items[1].completed_at").exists());
    }

    @Test
    void listMessagesShowsFailedAssistantWithErrorInCreationOrder() throws Exception {
        send("m-1", messageBody("q1")).andExpect(status().isCreated());
        server.respond(problem(429, "QUOTA_EXCEEDED"));
        send("m-2", messageBody("q2"));

        mockMvc.perform(get("/v1/conversations/{id}/messages", conversationId).param("page_size", "3"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(3))
                .andExpect(jsonPath("$.items[0].content").value("q1"))
                .andExpect(jsonPath("$.items[1].status").value("COMPLETED"))
                .andExpect(jsonPath("$.items[2].content").value("q2"))
                .andExpect(jsonPath("$.next_page_token").value("3"));
        mockMvc.perform(get("/v1/conversations/{id}/messages", conversationId).param("page_token", "3"))
                .andExpect(jsonPath("$.items[0].status").value("FAILED"))
                .andExpect(jsonPath("$.items[0].content").value(org.hamcrest.Matchers.nullValue()))
                .andExpect(jsonPath("$.items[0].error.code").value("QUOTA_EXCEEDED"))
                .andExpect(jsonPath("$.next_page_token").value(org.hamcrest.Matchers.nullValue()));
    }

    @Test
    void invalidPagingIsInvalidRequest() throws Exception {
        expectProblem(
                mockMvc.perform(
                        get("/v1/conversations/{id}/messages", conversationId).param("page_size", "101")),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
        expectProblem(
                mockMvc.perform(
                        get("/v1/conversations/{id}/messages", conversationId).param("page_token", "x")),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }
}
