package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.application.ConversationExportResponse;
import aiops.target.chat.conversation.application.ConversationExportService;
import aiops.target.chat.conversation.application.ConversationForkService;
import aiops.target.chat.conversation.application.ConversationImportRequest;
import aiops.target.chat.conversation.application.ConversationService;
import aiops.target.chat.conversation.application.CreateConversationCommand;
import aiops.target.chat.conversation.application.ForkConversationRequest;
import aiops.target.chat.conversation.application.SendMessageCommand;
import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.MessageContent;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.HeaderNames;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.util.Optional;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/chat-api.openapi.yaml {@code conversations}. */
@RestController
@RequestMapping("/v1/conversations")
public class ConversationController {

    private final ConversationService service;
    private final ConversationExportService exportService;
    private final ConversationForkService forkService;

    public ConversationController(
            ConversationService service, ConversationExportService exportService, ConversationForkService forkService) {
        this.service = service;
        this.exportService = exportService;
        this.forkService = forkService;
    }

    /** operationId {@code createConversation}. 같은 멱등 키·같은 본문 재요청은 같은 201 응답. */
    @PostMapping
    public ResponseEntity<ConversationResponse> createConversation(
            @RequestHeader(HeaderNames.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @Valid @RequestBody CreateConversationRequest request) {
        Conversation conversation = service.createConversation(new CreateConversationCommand(
                new WorkspaceId(request.workspaceId()),
                new AgentId(request.agentId()),
                Optional.ofNullable(request.title()),
                new IdempotencyKey(idempotencyKey)));
        return ResponseEntity.created(URI.create("/v1/conversations/" + conversation.id()))
                .body(ConversationResponse.from(conversation));
    }

    /** operationId {@code listConversations}. 워크스페이스 대화 목록, 최신 생성 순. */
    @GetMapping
    public ConversationListResponse listConversations(
            @RequestParam("workspace_id") UUID workspaceId,
            @RequestParam(name = "q", required = false) String query,
            @RequestParam(name = "page_token", required = false) String pageToken,
            @RequestParam(name = "trash", defaultValue = "false") boolean trash,
            @RequestParam(name = "limit", defaultValue = "20") @Min(1) @Max(100) int limit) {
        return ConversationListResponse.from(service.searchConversations(
                new WorkspaceId(workspaceId),
                query,
                Optional.ofNullable(pageToken).filter(value -> !value.isBlank()),
                limit,
                trash));
    }

    /** operationId {@code conversationLineage}. 부모·자식 분기 계보. */
    @GetMapping("/{conversation_id}/lineage")
    public ConversationLineageResponse lineage(@PathVariable("conversation_id") UUID conversationId) {
        ConversationId id = new ConversationId(conversationId);
        service.getConversation(id);
        return ConversationLineageResponse.from(id.value(), forkService.lineage(id));
    }

    /** operationId {@code conversationLineageTree}. 조상·모든 자손. */
    @GetMapping("/{conversation_id}/lineage/tree")
    public ConversationLineageTreeResponse lineageTree(@PathVariable("conversation_id") UUID conversationId) {
        ConversationId id = new ConversationId(conversationId);
        service.getConversation(id);
        return ConversationLineageTreeResponse.from(id.value(), forkService.lineageTree(id));
    }

    /** operationId {@code forkConversation}. 지정 메시지까지 새 대화로 분기. */
    @PostMapping("/{conversation_id}/fork")
    public ResponseEntity<ConversationResponse> forkConversation(
            @PathVariable("conversation_id") UUID conversationId, @Valid @RequestBody ForkConversationRequest request) {
        Conversation conversation = service.getConversation(
                forkService.fork(new ConversationId(conversationId), request.throughMessageId()));
        return ResponseEntity.created(URI.create("/v1/conversations/" + conversation.id()))
                .body(ConversationResponse.from(conversation));
    }

    /** operationId {@code exportConversation}. 메시지·요약 JSON 내보내기. */
    @GetMapping("/{conversation_id}/export")
    public ConversationExportResponse exportConversation(@PathVariable("conversation_id") UUID conversationId) {
        return exportService.export(new ConversationId(conversationId));
    }

    /** operationId {@code importConversation}. user/assistant 완료 쌍을 새 대화로 저장. */
    @PostMapping("/import")
    public ResponseEntity<ConversationResponse> importConversation(
            @Valid @RequestBody ConversationImportRequest request) {
        Conversation conversation = service.getConversation(exportService.importConversation(request));
        return ResponseEntity.created(URI.create("/v1/conversations/" + conversation.id()))
                .body(ConversationResponse.from(conversation));
    }

    /** operationId {@code restoreConversation}. 삭제된 대화 복구. */
    @PostMapping("/{conversation_id}/restore")
    public ResponseEntity<Void> restoreConversation(@PathVariable("conversation_id") UUID conversationId) {
        service.restoreConversation(new ConversationId(conversationId));
        return ResponseEntity.noContent().build();
    }

    /** operationId {@code deleteConversation}. 소프트 삭제. 부재·이미 삭제면 404. */
    @DeleteMapping("/{conversation_id}")
    public ResponseEntity<Void> deleteConversation(@PathVariable("conversation_id") UUID conversationId) {
        service.deleteConversation(new ConversationId(conversationId));
        return ResponseEntity.noContent().build();
    }

    /**
     * operationId {@code sendMessage}. 동기 처리: 어시스턴트 메시지 종료 후 201. Location은 이번 사용자 메시지 경로.
     */
    @PostMapping("/{conversation_id}/messages")
    public ResponseEntity<SendMessageResponse> sendMessage(
            @PathVariable("conversation_id") UUID conversationId,
            @RequestHeader(HeaderNames.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @RequestBody SendMessageRequest request) {
        MessageExchange exchange = service.sendMessage(new SendMessageCommand(
                new ConversationId(conversationId),
                new MessageContent(request.content()),
                new IdempotencyKey(idempotencyKey)));
        URI location = URI.create("/v1/conversations/" + conversationId + "/messages/"
                + exchange.userMessage().id());
        return ResponseEntity.created(location).body(SendMessageResponse.from(exchange));
    }

    /** operationId {@code listMessages}. 생성 시각 오름차순. */
    @GetMapping("/{conversation_id}/messages")
    public MessagePageResponse listMessages(
            @PathVariable("conversation_id") UUID conversationId,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(name = "page_token", required = false) String pageToken) {
        return MessagePageResponse.from(service.listMessages(
                new ConversationId(conversationId),
                pageSize,
                Optional.ofNullable(pageToken).filter(t -> !t.isBlank())));
    }
}
