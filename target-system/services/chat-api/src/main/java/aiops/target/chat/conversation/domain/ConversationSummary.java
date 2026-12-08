package aiops.target.chat.conversation.domain;

import java.util.ArrayList;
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
            String clipped = extract(text, perMessage);
            String line = message.role().name() + ": " + clipped + '\n';
            if (summary.length() + line.length() > MAX_SUMMARY_CHARS) {
                break;
            }
            summary.append(line);
        }
        return summary.length() == HEADER.length() ? "" : summary.toString().strip();
    }

    /** 기존 요약과 새 요약을 합치고 2,000자 상한을 유지한다. */
    public static String merge(String existing, String addition) {
        String left = existing == null ? "" : existing.replace(HEADER, "").strip();
        String right = addition == null ? "" : addition.replace(HEADER, "").strip();
        String body = (left + (left.isEmpty() || right.isEmpty() ? "" : "\n") + right).strip();
        if (body.isEmpty()) {
            return "";
        }
        String merged = HEADER + body;
        if (merged.length() <= MAX_SUMMARY_CHARS) {
            return merged;
        }
        int tail = MAX_SUMMARY_CHARS - HEADER.length() - 3;
        return HEADER + body.substring(body.length() - tail) + "...";
    }

    /**
     * 문장 선택: 첫 문장, 마지막 문장, 숫자가 있는 문장을 우선하고 남는 예산을 앞쪽 문장으로 채운다.
     *
     * <p>고정 앞부분 절단과 달리 메시지 끝·중간의 수치·사실 표식을 보존한다.
     */
    static String extract(String text, int budget) {
        if (text.length() <= budget) {
            return text;
        }
        String[] sentences = text.split("(?<=[.!?。？！])\\s+");
        if (sentences.length <= 1) {
            return clip(text, budget);
        }
        List<Integer> priority = new ArrayList<>();
        priority.add(0);
        priority.add(sentences.length - 1);
        for (int index = 1; index < sentences.length - 1; index++) {
            if (sentences[index].chars().anyMatch(Character::isDigit)) {
                priority.add(index);
            }
        }
        for (int index = 1; index < sentences.length - 1; index++) {
            if (!priority.contains(index)) {
                priority.add(index);
            }
        }
        boolean[] selected = new boolean[sentences.length];
        int used = 0;
        for (int index : priority) {
            if (selected[index]) {
                continue;
            }
            int cost = sentences[index].length() + 1;
            if (used + cost > budget) {
                continue;
            }
            selected[index] = true;
            used += cost;
        }
        StringBuilder result = new StringBuilder();
        for (int index = 0; index < sentences.length; index++) {
            if (!selected[index]) {
                continue;
            }
            if (!result.isEmpty()) {
                result.append(' ');
            }
            result.append(sentences[index]);
        }
        return clip(result.toString(), budget);
    }

    private static String clip(String text, int budget) {
        return text.length() <= budget ? text : text.substring(0, budget) + "...";
    }
}
