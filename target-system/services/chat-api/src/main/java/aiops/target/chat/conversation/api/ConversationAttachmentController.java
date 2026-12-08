package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.application.ConversationAttachmentService;
import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationId;
import jakarta.validation.Valid;
import java.net.URI;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/chat-api.openapi.yaml {@code conversation-attachments}. */
@RestController
@RequestMapping("/v1/conversations/{conversation_id}/attachments")
public class ConversationAttachmentController {

    private final ConversationAttachmentService service;

    public ConversationAttachmentController(ConversationAttachmentService service) {
        this.service = service;
    }

    /** operationId {@code uploadAttachment}. 텍스트 첨부 추가, 201. */
    @PostMapping
    public ResponseEntity<AttachmentResponse> uploadAttachment(
            @PathVariable("conversation_id") UUID conversationId, @Valid @RequestBody UploadAttachmentRequest request) {
        ConversationAttachment attachment = service.upload(
                new ConversationId(conversationId), request.filename(), request.mediaType(), request.content());
        return ResponseEntity.created(
                        URI.create("/v1/conversations/" + conversationId + "/attachments/" + attachment.id()))
                .body(AttachmentResponse.from(attachment));
    }

    /** operationId {@code listAttachments}. 대화 첨부 목록. */
    @GetMapping
    public AttachmentListResponse listAttachments(@PathVariable("conversation_id") UUID conversationId) {
        return new AttachmentListResponse(service.list(new ConversationId(conversationId)).stream()
                .map(AttachmentResponse::from)
                .toList());
    }

    /** operationId {@code deleteAttachment}. 204. */
    @DeleteMapping("/{attachment_id}")
    public ResponseEntity<Void> deleteAttachment(
            @PathVariable("conversation_id") UUID conversationId, @PathVariable("attachment_id") UUID attachmentId) {
        service.delete(new ConversationId(conversationId), new AttachmentId(attachmentId));
        return ResponseEntity.noContent().build();
    }
}
