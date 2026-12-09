package aiops.target.chat.conversation.application;

import java.util.regex.Pattern;

/** 증거 이미지 URL 정규화. 모델이 붙인 외부 호스트를 제거해 chat-api 상대 경로만 남긴다 (ADR-0061). */
final class EvidenceMarkdown {

    private static final Pattern EXTERNAL_EVIDENCE_IMAGE =
            Pattern.compile("!\\[([^\\]]*)\\]\\(https?://[^)\\s]*?(/v1/evidence/[^)\\s]+)\\)");

    private EvidenceMarkdown() {}

    static String normalize(String content) {
        return EXTERNAL_EVIDENCE_IMAGE.matcher(content).replaceAll("![$1]($2)");
    }
}
