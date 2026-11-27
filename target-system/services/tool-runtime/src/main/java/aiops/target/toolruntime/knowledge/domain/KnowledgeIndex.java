package aiops.target.toolruntime.knowledge.domain;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 절 단위 BM25 색인 (불변, 생성 시 1회 구축).
 *
 * <p>점수: {@code idf(t) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len / avgLen))}, {@code idf(t) = ln(1 + (N - df + 0.5) /
 * (df + 0.5))}, k1 = {@value #K1}, b = {@value #B}. 색인 대상 토큰 = 문서 제목 + 절 제목 + 본문. 질의어 중복은 1회로 계산.
 *
 * <p>순서 결정성: 점수 내림차순, 같은 점수는 문서 식별자·절 순서 오름차순. 점수 0 절 제외.
 */
public final class KnowledgeIndex {

    static final double K1 = 1.2;
    static final double B = 0.75;

    /** 발췌 최대 길이 (문자 수). */
    public static final int SNIPPET_MAX_LENGTH = 240;

    private final List<IndexedSection> sections;
    private final Map<String, Integer> documentFrequencies;
    private final double averageLength;

    private KnowledgeIndex(List<IndexedSection> sections) {
        this.sections = List.copyOf(sections);
        Map<String, Integer> frequencies = new HashMap<>();
        long totalLength = 0;
        for (IndexedSection section : sections) {
            totalLength += section.length();
            for (String term : section.termFrequencies().keySet()) {
                frequencies.merge(term, 1, Integer::sum);
            }
        }
        this.documentFrequencies = Map.copyOf(frequencies);
        this.averageLength = sections.isEmpty() ? 0 : (double) totalLength / sections.size();
    }

    /** 문서 목록의 색인 구축. 같은 문서 식별자 중복 시 {@link IllegalArgumentException}. */
    public static KnowledgeIndex build(List<KnowledgeDocument> documents) {
        Set<String> ids = new LinkedHashSet<>();
        List<IndexedSection> sections = new ArrayList<>();
        for (KnowledgeDocument document : documents) {
            if (!ids.add(document.documentId())) {
                throw new IllegalArgumentException("duplicate knowledge document: " + document.documentId());
            }
            int order = 0;
            for (KnowledgeSection section : document.sections()) {
                List<String> tokens = new ArrayList<>(Tokenizer.tokenize(document.title()));
                tokens.addAll(Tokenizer.tokenize(section.heading()));
                section.lines().forEach(line -> tokens.addAll(Tokenizer.tokenize(line)));
                Map<String, Integer> termFrequencies = new HashMap<>();
                tokens.forEach(token -> termFrequencies.merge(token, 1, Integer::sum));
                sections.add(
                        new IndexedSection(document, section, order++, Map.copyOf(termFrequencies), tokens.size()));
            }
        }
        return new KnowledgeIndex(sections);
    }

    public int sectionCount() {
        return sections.size();
    }

    /** 상위 topK 절. 색인 대상 토큰이 없는 질의는 빈 목록. */
    public List<SearchHit> search(String query, int topK) {
        if (topK < 1) {
            throw new IllegalArgumentException("topK must be positive");
        }
        Set<String> terms = new LinkedHashSet<>(Tokenizer.tokenize(query));
        List<Scored> scored = new ArrayList<>();
        for (IndexedSection section : sections) {
            double score = score(section, terms);
            if (score > 0) {
                scored.add(new Scored(section, score));
            }
        }
        scored.sort(Comparator.comparingDouble(Scored::score)
                .reversed()
                .thenComparing(s -> s.section().document().documentId())
                .thenComparingInt(s -> s.section().order()));
        return scored.stream()
                .limit(topK)
                .map(s -> new SearchHit(
                        s.section().document().documentId(),
                        s.section().document().title(),
                        s.section().section().heading(),
                        BigDecimal.valueOf(s.score()).setScale(4, RoundingMode.HALF_UP),
                        snippet(s.section().section(), terms)))
                .toList();
    }

    private double score(IndexedSection section, Set<String> terms) {
        double score = 0;
        int n = sections.size();
        for (String term : terms) {
            Integer tf = section.termFrequencies().get(term);
            if (tf == null) {
                continue;
            }
            int df = documentFrequencies.get(term);
            double idf = Math.log(1 + (n - df + 0.5) / (df + 0.5));
            double norm = K1 * (1 - B + B * section.length() / averageLength);
            score += idf * tf * (K1 + 1) / (tf + norm);
        }
        return score;
    }

    /** 서로 다른 질의어를 가장 많이 포함한 본문 줄 (동률이면 앞 줄). Markdown 목록·표 기호 제거, 길이 상한 적용. */
    private static String snippet(KnowledgeSection section, Set<String> terms) {
        String best = section.lines().getFirst();
        long bestMatches = -1;
        for (String line : section.lines()) {
            long matches = Tokenizer.tokenize(line).stream()
                    .filter(terms::contains)
                    .distinct()
                    .count();
            if (matches > bestMatches) {
                best = line;
                bestMatches = matches;
            }
        }
        String text = best.replaceFirst("^[-*]\\s+", "")
                .replaceAll("\\s*\\|\\s*", " | ")
                .replaceAll("^ \\| | \\| $", "")
                .strip();
        return text.length() <= SNIPPET_MAX_LENGTH ? text : text.substring(0, SNIPPET_MAX_LENGTH - 3) + "...";
    }

    private record IndexedSection(
            KnowledgeDocument document,
            KnowledgeSection section,
            int order,
            Map<String, Integer> termFrequencies,
            int length) {}

    private record Scored(IndexedSection section, double score) {}
}
