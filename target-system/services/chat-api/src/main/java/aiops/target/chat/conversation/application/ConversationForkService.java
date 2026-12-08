package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.ConversationId;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/** 대화 분기: 원본의 완료 메시지 쌍을 지정 메시지까지 복제한다. */
public final class ConversationForkService {

    private final ConversationExportService exportService;

    public ConversationForkService(ConversationExportService exportService) {
        this.exportService = exportService;
    }

    public ConversationId fork(ConversationId sourceId, UUID throughMessageId) {
        ConversationExportResponse source = exportService.export(sourceId);
        List<ConversationImportRequest.Message> selected = new ArrayList<>();
        boolean reached = false;
        for (ConversationExportResponse.Message message : source.messages()) {
            selected.add(new ConversationImportRequest.Message(message.role().toLowerCase(), message.content()));
            if (message.messageId().equals(throughMessageId)) {
                reached = true;
                break;
            }
        }
        if (!reached) {
            throw new IllegalArgumentException("through message is not in conversation: " + throughMessageId);
        }
        if (selected.size() % 2 != 0) {
            throw new IllegalArgumentException("fork point must be an assistant message");
        }
        String title = source.conversation().title() == null
                ? "fork"
                : source.conversation().title() + " (fork)";
        if (title.length() > 200) {
            title = title.substring(0, 200);
        }
        return exportService.importConversation(new ConversationImportRequest(
                source.conversation().workspaceId(), source.conversation().agentId(), title, selected));
    }
}
