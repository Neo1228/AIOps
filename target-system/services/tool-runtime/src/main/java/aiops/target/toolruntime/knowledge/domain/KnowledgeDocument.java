package aiops.target.toolruntime.knowledge.domain;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.regex.Pattern;

/**
 * 운영 문서 하나: 제목(H1)과 절(H2) 목록. 검색 단위는 절.
 *
 * @param documentId 문서 식별자 (파일 이름에서 확장자 제외)
 */
public record KnowledgeDocument(String documentId, String title, List<KnowledgeSection> sections) {

    /** Markdown 표 구분 줄 ({@code | --- | :-: |}). 검색 대상 제외. */
    private static final Pattern TABLE_DELIMITER_ROW = Pattern.compile("^\\|[\\s:|-]+\\|$");

    public KnowledgeDocument {
        Objects.requireNonNull(documentId, "documentId must not be null");
        Objects.requireNonNull(title, "title must not be null");
        sections = List.copyOf(sections);
    }

    /**
     * Markdown 분해: 첫 {@code # } 줄 = 제목, {@code ## } 줄마다 절 시작. 첫 {@code ## } 이전 본문은 제목 이름의 절. 빈 줄·표 구분 줄 제외.
     *
     * @throws IllegalArgumentException 제목 부재
     */
    public static KnowledgeDocument parse(String documentId, String markdown) {
        String title = null;
        String heading = null;
        List<String> lines = new ArrayList<>();
        List<KnowledgeSection> sections = new ArrayList<>();
        for (String line : markdown.split("\\R")) {
            if (title == null && line.startsWith("# ")) {
                title = line.substring(2).strip();
                heading = title;
            } else if (line.startsWith("## ")) {
                addSection(sections, heading, lines);
                heading = line.substring(3).strip();
                lines.clear();
            } else if (title != null) {
                lines.add(line);
            }
        }
        if (title == null) {
            throw new IllegalArgumentException("knowledge document has no title: " + documentId);
        }
        addSection(sections, heading, lines);
        return new KnowledgeDocument(documentId, title, sections);
    }

    private static void addSection(List<KnowledgeSection> sections, String heading, List<String> lines) {
        List<String> content = lines.stream()
                .map(String::strip)
                .filter(line ->
                        !line.isEmpty() && !TABLE_DELIMITER_ROW.matcher(line).matches())
                .toList();
        if (heading != null && !content.isEmpty()) {
            sections.add(new KnowledgeSection(heading, content));
        }
    }
}
