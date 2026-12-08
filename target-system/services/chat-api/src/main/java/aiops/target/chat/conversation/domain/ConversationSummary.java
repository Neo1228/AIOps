package aiops.target.chat.conversation.domain;

import java.util.List;

/**
 * 맥락 예산에서 제외되는 오래된 메시지의 추출 요약. LLM 없이 역할·앞부분을 보존한다.
 *
 * <p>L1 기준선이다. 의미 요약은 후속 LLM 요약으로 교체한다 (ADR-0030).
 */
public final class ConversationSummary {

    public static final int MAX_SUMMARY_CHARS = 2_000;
    public static final int MAX_MESSAGE_CHARS = 160;
    private static final String HEADER = "Earlier conversation summary (extractive):\n";

    private ConversationSummary() {}

    /** 오래된 메시지를 역할·앞부분 중심으로 요약한다. 빈 목록이면 빈 문자열. */
    public static String of(List<InputMessage> messages) {
        if (messages.isEmpty()) {
            return "";
        }
        int perMessage =
                Math.max(20, Math.min(MAX_MESSAGE_CHARS, (MAX_SUMMARY_CHARS - HEADER.length()) / messages.size()));
        StringBuilder summary = new StringBuilder(HEADER);
        for (InputMessage message : messages) {
            String text = message.content().replaceAll("\\s+", " ").strip();
            if (text.isEmpty()) {
                continue;
            }
            String clipped = text.length() <= perMessage ? text : text.substring(0, perMessage) + "...";
            String line = message.role().name() + ": " + clipped + '\n';
            if (summary.length() + line.length() > MAX_SUMMARY_CHARS) {
                break;
            }
            summary.append(line);
        }
        return summary.length() == HEADER.length() ? "" : summary.toString().strip();
    }
}
