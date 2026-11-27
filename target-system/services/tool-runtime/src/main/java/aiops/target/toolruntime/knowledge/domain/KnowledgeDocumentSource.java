package aiops.target.toolruntime.knowledge.domain;

import java.util.List;

/** 검색 대상 문서 묶음 공급 포트. */
public interface KnowledgeDocumentSource {

    /** 문서 전부 (문서 식별자 오름차순). */
    List<KnowledgeDocument> loadDocuments();
}
