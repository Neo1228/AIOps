package aiops.target.chat.conversation.domain;

import java.util.List;
import java.util.Objects;
import java.util.Optional;

/** 메시지 목록 한 페이지 (생성 시각 오름차순). nextPageToken은 다음 페이지 존재 시에만 값 보유. */
public record MessagePage(List<Message> items, Optional<String> nextPageToken) {

    public MessagePage {
        items = List.copyOf(Objects.requireNonNull(items, "items must not be null"));
        Objects.requireNonNull(nextPageToken, "nextPageToken must not be null");
    }
}
