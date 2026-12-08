package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.application.ConversationAttachmentService;
import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import aiops.target.chat.conversation.domain.ConversationId;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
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

    /** operationId {@code searchAttachments}. 첨부 본문 키워드 검색. */
    @GetMapping("/search")
    public AttachmentSearchResponse searchAttachments(
            @PathVariable("conversation_id") UUID conversationId,
            @RequestParam("q") @NotBlank @Size(max = 200) String query,
            @RequestParam(name = "limit", defaultValue = "5") @Min(1) @Max(10) int limit) {
        return AttachmentSearchResponse.from(service.search(new ConversationId(conversationId), query, limit));
    }

    /** operationId {@code getAttachment}. 본문 포함 조회. */
    @GetMapping("/{attachment_id}")
    public AttachmentContentResponse getAttachment(
            @PathVariable("conversation_id") UUID conversationId, @PathVariable("attachment_id") UUID attachmentId) {
        return AttachmentContentResponse.from(
                service.get(new ConversationId(conversationId), new AttachmentId(attachmentId)));
    }

    /** operationId {@code downloadAttachment}. 원문 다운로드. */
    @GetMapping("/{attachment_id}/content")
    public ResponseEntity<byte[]> downloadAttachment(
            @PathVariable("conversation_id") UUID conversationId, @PathVariable("attachment_id") UUID attachmentId) {
        ConversationAttachment attachment =
                service.get(new ConversationId(conversationId), new AttachmentId(attachmentId));
        byte[] body = attachment.content().getBytes(StandardCharsets.UTF_8);
        ContentDisposition disposition = ContentDisposition.attachment()
                .filename(attachment.filename(), StandardCharsets.UTF_8)
                .build();
        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType(attachment.mediaType()))
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition.toString())
                .body(body);
    }

    /** operationId {@code updateAttachment}. 파일명·미디어 타입·내용 교체. */
    @PutMapping("/{attachment_id}")
    public AttachmentResponse updateAttachment(
            @PathVariable("conversation_id") UUID conversationId,
            @PathVariable("attachment_id") UUID attachmentId,
            @Valid @RequestBody UploadAttachmentRequest request) {
        return AttachmentResponse.from(service.update(
                new ConversationId(conversationId),
                new AttachmentId(attachmentId),
                request.filename(),
                request.mediaType(),
                request.content()));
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
