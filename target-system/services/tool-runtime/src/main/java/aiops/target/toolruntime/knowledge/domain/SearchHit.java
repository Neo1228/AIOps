package aiops.target.toolruntime.knowledge.domain;

import java.math.BigDecimal;

/**
 * 검색 결과 하나 (절 단위).
 *
 * @param score BM25 점수, 소수 넷째 자리 반올림
 * @param snippet 질의어가 가장 많이 나온 본문 줄 (최대 {@value KnowledgeIndex#SNIPPET_MAX_LENGTH}자)
 */
public record SearchHit(String documentId, String title, String section, BigDecimal score, String snippet) {}
