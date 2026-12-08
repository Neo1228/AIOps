package aiops.target.chat.conversation.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/** 계약 {@code UploadAttachmentRequest}. 텍스트 문서만 허용. */
public record UploadAttachmentRequest(
        @JsonProperty("filename") @NotBlank @Size(max = 128) String filename,

        @JsonProperty("media_type") @Size(max = 64) String mediaType,

        @JsonProperty("content") @NotBlank @Size(max = 4000) String content) {}
