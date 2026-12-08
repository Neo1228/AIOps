package aiops.target.chat.conversation.domain;

import java.util.List;
import java.util.Objects;
import java.util.Optional;

/** 대화 목록 한 페이지. nextPageToken은 다음 페이지 존재 시에만 값 보유. */
public record ConversationPage(List<Conversation> items, Optional<String> nextPageToken) {

    public ConversationPage {
        items = List.copyOf(Objects.requireNonNull(items, "items must not be null"));
        Objects.requireNonNull(nextPageToken, "nextPageToken must not be null");
    }
}
