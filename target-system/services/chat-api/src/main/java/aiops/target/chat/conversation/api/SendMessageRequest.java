package aiops.target.chat.conversation.api;

import com.fasterxml.jackson.annotation.JsonProperty;

/** 계약 {@code SendMessageRequest}. content 검증(누락·빈 내용·길이 초과 → 400 INVALID_MESSAGE)은 도메인 {@code MessageContent}. */
public record SendMessageRequest(@JsonProperty("content") String content) {}
