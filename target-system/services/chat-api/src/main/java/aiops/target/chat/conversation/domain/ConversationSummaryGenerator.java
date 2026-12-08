package aiops.target.chat.conversation.domain;

import java.util.List;

/** 대화 요약 생성 포트. 실패 시 호출자가 추출 요약으로 대체한다. */
public interface ConversationSummaryGenerator {

    SummaryGeneration summarize(WorkspaceId workspaceId, List<InputMessage> messages);
}
