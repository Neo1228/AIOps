package aiops.target.chat.conversation.api;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.chat.config.InMemoryApplicationConfiguration;
import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationRepository;
import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(ConversationAttachmentController.class)
@Import(InMemoryApplicationConfiguration.class)
class ConversationAttachmentControllerTests {

    @Autowired
    MockMvc mockMvc;

    @Autowired
    InMemoryConversationRepository conversations;

    ConversationId conversationId;

    @BeforeEach
    void setUp() {
        conversationId = ConversationId.newId();
        conversations.add(new Conversation(
                conversationId,
                WorkspaceId.newId(),
                AgentId.newId(),
                Optional.of("t"),
                new IdempotencyKey("c-" + UUID.randomUUID()),
                Instant.parse("2026-12-08T00:00:00Z")));
    }

    @Test
    void uploadsListsAndDeletesAttachment() throws Exception {
        String body = mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId.value())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "notes.md", "media_type": "text/markdown", "content": "# hello"}
                                """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.filename").value("notes.md"))
                .andExpect(jsonPath("$.media_type").value("text/markdown"))
                .andExpect(jsonPath("$.content_chars").value(7))
                .andReturn()
                .getResponse()
                .getContentAsString();
        String attachmentId = com.jayway.jsonpath.JsonPath.read(body, "$.attachment_id");

        mockMvc.perform(get("/v1/conversations/{id}/attachments", conversationId.value()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].filename").value("notes.md"));
        mockMvc.perform(get("/v1/conversations/{id}/attachments/search", conversationId.value())
                        .param("q", "hello"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].filename").value("notes.md"))
                .andExpect(jsonPath("$.items[0].snippet").value(org.hamcrest.Matchers.containsString("hello")));
        mockMvc.perform(get("/v1/conversations/{id}/attachments/search", conversationId.value())
                        .param("q", "missing"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(0));

        mockMvc.perform(get("/v1/conversations/{id}/attachments/{attachmentId}", conversationId.value(), attachmentId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.filename").value("notes.md"))
                .andExpect(jsonPath("$.content").value("# hello"));

        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put(
                                "/v1/conversations/{id}/attachments/{attachmentId}",
                                conversationId.value(),
                                attachmentId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "updated.txt", "content": "updated"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.filename").value("updated.txt"))
                .andExpect(jsonPath("$.content_chars").value(7));

        mockMvc.perform(get(
                        "/v1/conversations/{id}/attachments/{attachmentId}/content",
                        conversationId.value(),
                        attachmentId))
                .andExpect(status().isOk())
                .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.content()
                        .string("updated"))
                .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.header()
                        .string("Content-Disposition", org.hamcrest.Matchers.containsString("updated.txt")));

        mockMvc.perform(delete(
                        "/v1/conversations/{id}/attachments/{attachmentId}", conversationId.value(), attachmentId))
                .andExpect(status().isNoContent());
        mockMvc.perform(get("/v1/conversations/{id}/attachments", conversationId.value()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(0));
    }

    @Test
    void rejectsThirdAttachment() throws Exception {
        for (int index = 0; index < 2; index++) {
            upload("file" + index + ".txt", "content");
        }

        mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId.value())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "third.txt", "content": "third"}
                                """))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("ATTACHMENT_LIMIT_EXCEEDED"));
    }

    @Test
    void rejectsInvalidMediaTypeAndEmptyContent() throws Exception {
        mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId.value())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "x.bin", "media_type": "application/octet-stream", "content": "x"}
                                """))
                .andExpect(status().isUnprocessableContent())
                .andExpect(jsonPath("$.code").value("INVALID_ATTACHMENT"));
        mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId.value())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "x.txt", "content": ""}
                                """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
    }

    @Test
    void rejectsInvalidSearchParameters() throws Exception {
        mockMvc.perform(get("/v1/conversations/{id}/attachments/search", conversationId.value()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
        mockMvc.perform(get("/v1/conversations/{id}/attachments/search", conversationId.value())
                        .param("q", "x")
                        .param("limit", "11"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
        mockMvc.perform(get("/v1/conversations/{id}/attachments/search", conversationId.value())
                        .param("q", " "))
                .andExpect(status().isBadRequest());
        mockMvc.perform(get("/v1/conversations/{id}/attachments/search", conversationId.value())
                        .param("q", "x".repeat(201)))
                .andExpect(status().isBadRequest());
    }

    @Test
    void rejectsInvalidUpdateAndMissingContent() throws Exception {
        String body = mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId.value())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "x.txt", "content": "x"}
                                """))
                .andExpect(status().isCreated())
                .andReturn()
                .getResponse()
                .getContentAsString();
        String attachmentId = com.jayway.jsonpath.JsonPath.read(body, "$.attachment_id");

        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put(
                                "/v1/conversations/{id}/attachments/{attachmentId}",
                                conversationId.value(),
                                attachmentId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "x.bin", "media_type": "application/pdf", "content": "x"}
                                """))
                .andExpect(status().isUnprocessableContent())
                .andExpect(jsonPath("$.code").value("INVALID_ATTACHMENT"));
        mockMvc.perform(get(
                        "/v1/conversations/{id}/attachments/{attachmentId}", conversationId.value(), UUID.randomUUID()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("ATTACHMENT_NOT_FOUND"));
    }

    @Test
    void unknownConversationAndAttachmentAreNotFound() throws Exception {
        mockMvc.perform(get("/v1/conversations/{id}/attachments", UUID.randomUUID()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("CONVERSATION_NOT_FOUND"));
        mockMvc.perform(delete(
                        "/v1/conversations/{id}/attachments/{attachmentId}", conversationId.value(), UUID.randomUUID()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("ATTACHMENT_NOT_FOUND"));
    }

    private void upload(String filename, String content) throws Exception {
        mockMvc.perform(post("/v1/conversations/{id}/attachments", conversationId.value())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"filename": "%s", "content": "%s"}
                                """.formatted(filename, content)))
                .andExpect(status().isCreated());
    }
}
