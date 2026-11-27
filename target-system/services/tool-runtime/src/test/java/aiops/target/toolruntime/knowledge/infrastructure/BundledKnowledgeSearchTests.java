package aiops.target.toolruntime.knowledge.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.toolruntime.knowledge.domain.KnowledgeDocument;
import aiops.target.toolruntime.knowledge.domain.KnowledgeIndex;
import aiops.target.toolruntime.knowledge.domain.KnowledgeSearchTool;
import aiops.target.toolruntime.knowledge.domain.SearchHit;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** 서비스에 포함된 문서 묶음 대상 검색 결과 확인. */
class BundledKnowledgeSearchTests {

    private final List<KnowledgeDocument> documents =
            new ClasspathKnowledgeDocumentSource(ClasspathKnowledgeDocumentSource.DEFAULT_LOCATION).loadDocuments();
    private final KnowledgeIndex index = KnowledgeIndex.build(documents);

    @Test
    void loadsBundledDocumentsSortedById() {
        assertThat(documents)
                .extracting(KnowledgeDocument::documentId)
                .containsExactly(
                        "agent-runs",
                        "error-handling",
                        "model-aliases",
                        "quota-policy",
                        "request-timeouts",
                        "tool-catalog");
    }

    @Test
    void findsExpectedSectionForOperationalQuestions() {
        assertTopHit("workspace quota exceeded 429", "quota-policy", "Quota exceeded");
        assertTopHit("which model does aiops-chat-small use", "model-aliases", "Alias routing");
        assertTopHit("timeout for llm-gateway to model provider", "request-timeouts", "Timeout budget");
        assertTopHit("max_steps limit INCOMPLETE", "agent-runs", "Step limit");
        assertTopHit("idempotency key reused", "error-handling", "Idempotent requests");
        assertTopHit("tool execution timeout", "tool-catalog", "Execution timeouts");
    }

    @Test
    void toolOutputListsRankedResultsWithSnippets() {
        KnowledgeSearchTool tool = new KnowledgeSearchTool(index);

        Map<String, Object> output =
                tool.execute(tool.inputSchema().validate(Map.of("query", "reservation expire", "top_k", 2)));

        assertThat(output).containsEntry("query", "reservation expire");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> results = (List<Map<String, Object>>) output.get("results");
        assertThat(results).hasSize(2);
        assertThat(results.getFirst())
                .containsEntry("document_id", "quota-policy")
                .containsEntry("section", "Reservation before model calls")
                .containsKeys("title", "score", "snippet");
    }

    private void assertTopHit(String query, String documentId, String section) {
        SearchHit top = index.search(query, 1).getFirst();
        assertThat(List.of(top.documentId(), top.section()))
                .as("top hit for '%s'", query)
                .containsExactly(documentId, section);
    }
}
