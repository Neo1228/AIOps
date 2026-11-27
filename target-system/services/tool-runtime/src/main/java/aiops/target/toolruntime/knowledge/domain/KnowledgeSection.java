package aiops.target.toolruntime.knowledge.domain;

import java.util.List;
import java.util.Objects;

/** 문서의 절 하나: 절 제목(H2)과 빈 줄을 뺀 본문 줄. */
public record KnowledgeSection(String heading, List<String> lines) {

    public KnowledgeSection {
        Objects.requireNonNull(heading, "heading must not be null");
        lines = List.copyOf(lines);
    }
}
