package aiops.target.toolruntime.mcp.application;

import aiops.target.toolruntime.knowledge.domain.KnowledgeDocument;
import aiops.target.toolruntime.knowledge.domain.KnowledgeSection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** MCP {@code resources/list}·{@code resources/read}. 번들 운영 문서를 {@code aiops://knowledge/{id}}로 노출한다. */
public final class McpResourceService {

    private static final String PREFIX = "aiops://knowledge/";
    private final List<KnowledgeDocument> documents;

    public McpResourceService(List<KnowledgeDocument> documents) {
        this.documents = List.copyOf(documents);
    }

    public List<Map<String, Object>> list() {
        return documents.stream()
                .map(document -> {
                    Map<String, Object> resource = new LinkedHashMap<>();
                    resource.put("uri", PREFIX + document.documentId());
                    resource.put("name", document.title());
                    resource.put("description", document.title());
                    resource.put("mimeType", "text/markdown");
                    return resource;
                })
                .toList();
    }

    public boolean exists(String uri) {
        return documents.stream().anyMatch(document -> uri.equals(PREFIX + document.documentId()));
    }

    public Map<String, Object> read(Map<String, Object> params) {
        if (params == null || !(params.get("uri") instanceof String uri)) {
            throw new McpProtocolException(-32602, "resources/read.params.uri is required");
        }
        String documentId = uri.startsWith(PREFIX) ? uri.substring(PREFIX.length()) : "";
        KnowledgeDocument document = documents.stream()
                .filter(candidate -> candidate.documentId().equals(documentId))
                .findFirst()
                .orElseThrow(() -> new McpProtocolException(-32602, "resource not found: " + uri));
        return Map.of("contents", List.of(Map.of("uri", uri, "mimeType", "text/markdown", "text", markdown(document))));
    }

    private static String markdown(KnowledgeDocument document) {
        StringBuilder text = new StringBuilder("# ").append(document.title()).append('\n');
        for (KnowledgeSection section : document.sections()) {
            text.append("\n## ").append(section.heading()).append('\n');
            for (String line : section.lines()) {
                text.append(line).append('\n');
            }
        }
        return text.toString();
    }
}
