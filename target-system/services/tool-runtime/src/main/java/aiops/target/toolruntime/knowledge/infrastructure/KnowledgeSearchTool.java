package aiops.target.toolruntime.knowledge.infrastructure;

import aiops.target.toolruntime.knowledge.domain.KnowledgeIndex;
import aiops.target.toolruntime.knowledge.domain.SearchHit;
import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/** {@code knowledge_search} 툴: 번들 운영 문서의 절 단위 키워드 검색 (BM25). */
public final class KnowledgeSearchTool implements Tool {

    public static final ToolName NAME = new ToolName("knowledge_search");

    static final int MAX_TOP_K = 10;
    static final int DEFAULT_TOP_K = 3;

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(
            InputProperty.requiredString(
                    "query",
                    "Keywords to search for in platform operations documents. Example: quota exceeded",
                    1,
                    256),
            InputProperty.optionalInteger("top_k", "Maximum number of results", 1, MAX_TOP_K, DEFAULT_TOP_K));

    private final KnowledgeIndex index;

    public KnowledgeSearchTool(KnowledgeIndex index) {
        this.index = Objects.requireNonNull(index, "index must not be null");
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Searches the platform operations documents (quota policy, model aliases, timeouts, error responses, "
                + "agent run documentation, tool catalog) and returns the best matching sections with a snippet. "
                + "Use only for policy or document questions; do not use for arithmetic.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String query = arguments.string("query");
        List<Map<String, Object>> results = index.search(query, Math.toIntExact(arguments.integer("top_k"))).stream()
                .map(KnowledgeSearchTool::toOutput)
                .toList();
        Map<String, Object> output = new LinkedHashMap<>();
        output.put("query", query);
        output.put("results", results);
        return output;
    }

    private static Map<String, Object> toOutput(SearchHit hit) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("document_id", hit.documentId());
        result.put("title", hit.title());
        result.put("section", hit.section());
        result.put("score", hit.score());
        result.put("snippet", hit.snippet());
        return result;
    }
}
