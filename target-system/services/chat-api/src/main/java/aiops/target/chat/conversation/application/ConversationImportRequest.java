package aiops.target.chat.conversation.application;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.UUID;

/** 대화 가져오기 요청. user/assistant 쌍을 순서대로 저장한다. */
public record ConversationImportRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("agent_id") @NotNull UUID agentId,
        @Size(max = 200) String title,
        @NotEmpty List<@Valid Message> messages,
        @Size(max = 2) List<@Valid Attachment> attachments) {

    public record Message(
            @NotBlank String role,
            @NotBlank @Size(max = 8000) String content) {}

    public record Attachment(
            @NotBlank @Size(max = 128) String filename,
            @Size(max = 64) String mediaType,
            @NotBlank @Size(max = 4000) String content) {}
}
