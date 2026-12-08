package aiops.target.chat.conversation.domain;

import java.util.Objects;

/** 요약 생성 결과와 출처. 저장 요약의 생성기·프롬프트 버전 추적에 사용. */
public record SummaryGeneration(String content, String generator, int promptVersion) {

    public static final String EXTRACTIVE = "extractive";
    public static final String LLM = "llm";

    public SummaryGeneration {
        Objects.requireNonNull(content, "content must not be null");
        Objects.requireNonNull(generator, "generator must not be null");
        if (promptVersion < 1) {
            throw new IllegalArgumentException("promptVersion must be positive");
        }
    }

    public static SummaryGeneration extractive(String content) {
        return new SummaryGeneration(content, EXTRACTIVE, 1);
    }

    public static SummaryGeneration llm(String content, int promptVersion) {
        return new SummaryGeneration(content, LLM, promptVersion);
    }
}
